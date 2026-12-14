import type {
  JobStatusResponse,
  PublishResponse,
  WebsiteListResponse,
} from "@proofolio/contract-types";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ApiError, NetworkError } from "../../api/index.ts";
import { PublishDialog, type PublishClient, type PublishDialogProps } from "./PublishDialog.tsx";

function jobResponse(
  status: JobStatusResponse["status"],
  extra: Partial<JobStatusResponse> = {},
): JobStatusResponse {
  return {
    jobId: "job-456",
    status,
    tasks: [{ taskId: "task-cv", sourceType: "CV", status: "COMPLETED" }],
    warnings: [],
    websiteId: "website-456",
    ...extra,
  };
}

function websiteList(
  websites: WebsiteListResponse["websites"] = [
    {
      websiteId: "website-other",
      jobId: "job-other",
      status: "PUBLISHED",
      templateId: "minimal",
      slug: "other",
      url: "https://other.ourdomain.com",
      createdAt: "2026-11-16T10:00:00Z",
      updatedAt: "2026-11-16T10:05:00Z",
    },
    {
      websiteId: "website-456",
      jobId: "job-456",
      status: "PREVIEW_READY",
      templateId: "classic",
      createdAt: "2026-11-17T14:33:00Z",
      updatedAt: "2026-11-17T14:35:00Z",
    },
  ],
): WebsiteListResponse {
  return { websites };
}

function makeClient(overrides: Partial<PublishClient> = {}): {
  client: PublishClient;
  publishWebsite: ReturnType<typeof vi.fn<PublishClient["publishWebsite"]>>;
  listWebsites: ReturnType<typeof vi.fn<PublishClient["listWebsites"]>>;
  getJob: ReturnType<typeof vi.fn<PublishClient["getJob"]>>;
} {
  const publishWebsite = vi.fn<PublishClient["publishWebsite"]>(
    overrides.publishWebsite ??
      (async (_websiteId, { slug }): Promise<PublishResponse> => ({
        websiteId: "website-456",
        slug,
        status: "PUBLISHING",
      })),
  );
  const listWebsites = vi.fn<PublishClient["listWebsites"]>(
    overrides.listWebsites ?? (async () => websiteList()),
  );
  const getJob = vi.fn<PublishClient["getJob"]>(
    overrides.getJob ?? (async () => jobResponse("PUBLISHING")),
  );
  return {
    client: { publishWebsite, listWebsites, getJob },
    publishWebsite,
    listWebsites,
    getJob,
  };
}

function renderDialog(
  client: PublishClient,
  props: Partial<Omit<PublishDialogProps, "websiteId" | "client">> = {},
) {
  const onClose = vi.fn();
  const utils = render(
    <PublishDialog websiteId="website-456" onClose={onClose} client={client} {...props} />,
  );
  return { ...utils, onClose };
}

const slugInput = () => screen.getByLabelText("Site address") as HTMLInputElement;
const publishButton = () => screen.getByRole("button", { name: /^Publish$/ });

describe("PublishDialog validation and request errors", () => {
  it("shows a live domain preview as the user types", async () => {
    const user = userEvent.setup();
    const { client } = makeClient();
    renderDialog(client);

    expect(screen.getByText("your-name.ourdomain.com")).toBeInTheDocument();
    await user.type(slugInput(), "alex-popescu");
    expect(screen.getByText("alex-popescu.ourdomain.com")).toBeInTheDocument();
  });

  it.each([
    ["", "Enter an address for your site."],
    ["a".repeat(64), "Use at most 63 characters."],
    ["Alex", "Use only lowercase letters, digits and hyphens."],
    ["alex_1", "Use only lowercase letters, digits and hyphens."],
    ["-alex", "The address can't start or end with a hyphen."],
    ["alex-", "The address can't start or end with a hyphen."],
  ])("validates rule %j on the client without calling publishWebsite", async (value, expected) => {
    const user = userEvent.setup();
    const { client, publishWebsite } = makeClient();
    renderDialog(client);

    if (value !== "") {
      await user.type(slugInput(), value);
    }
    await user.click(publishButton());

    expect(slugInput()).toHaveAttribute("aria-invalid", "true");
    expect(slugInput()).toHaveAccessibleDescription(expect.stringContaining(expected));
    expect(slugInput()).toHaveFocus();
    expect(publishWebsite).not.toHaveBeenCalled();
  });

  it("sends reserved names to the server and shows the 422 message on the field", async () => {
    const user = userEvent.setup();
    const { client, publishWebsite } = makeClient({
      publishWebsite: async () => {
        throw new ApiError({
          status: 422,
          code: "VALIDATION_ERROR",
          message: "Reserved subdomain names cannot be used.",
          requestId: "req-reserved",
          details: [{ field: "slug", message: "That address is reserved." }],
        });
      },
    });
    renderDialog(client);

    await user.type(slugInput(), "www");
    await user.click(publishButton());

    expect(publishWebsite).toHaveBeenCalledWith(
      "website-456",
      { slug: "www" },
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(slugInput()).toHaveAccessibleDescription(
      expect.stringContaining("That address is reserved."),
    );
    expect(slugInput()).toHaveFocus();
  });

  it("shows Address already taken on the field on 409 SLUG_TAKEN", async () => {
    const user = userEvent.setup();
    const { client } = makeClient({
      publishWebsite: async () => {
        throw new ApiError({
          status: 409,
          code: "SLUG_TAKEN",
          message: "The requested subdomain is unavailable.",
          requestId: "req-taken",
        });
      },
    });
    renderDialog(client);

    await user.type(slugInput(), "alex-popescu");
    await user.click(publishButton());

    expect(slugInput()).toHaveAttribute("aria-invalid", "true");
    expect(slugInput()).toHaveAccessibleDescription(
      expect.stringContaining("Address already taken. Try another one."),
    );
  });

  it("explains the conflict on 409 SLUG_CONFLICT without a Retry button", async () => {
    const user = userEvent.setup();
    const { client } = makeClient({
      publishWebsite: async () => {
        throw new ApiError({
          status: 409,
          code: "SLUG_CONFLICT",
          message: "Already published under another slug.",
          requestId: "req-conflict",
        });
      },
    });
    renderDialog(client);

    await user.type(slugInput(), "alex-new");
    await user.click(publishButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("already published under another address");
    expect(alert).toHaveTextContent("req-conflict");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it.each([
    [
      "NetworkError",
      new NetworkError(new TypeError("offline")),
      "Could not reach the server. Check your connection and try again.",
    ],
    [
      "500 INTERNAL_ERROR",
      new ApiError({
        status: 500,
        code: "INTERNAL_ERROR",
        message: "Internal failure",
        requestId: "req-500",
      }),
      "We couldn't start publishing right now. Please try again.",
    ],
  ])("shows %s with Retry and succeeds when repeated", async (_label, failure, expectedMessage) => {
    const user = userEvent.setup();
    const { client, publishWebsite } = makeClient();
    publishWebsite.mockRejectedValueOnce(failure).mockResolvedValueOnce({
      websiteId: "website-456",
      slug: "alex-popescu",
      status: "PUBLISHED",
      url: "https://alex-popescu.ourdomain.com",
    });

    renderDialog(client);
    await user.type(slugInput(), "alex-popescu");
    await user.click(publishButton());

    expect(await screen.findByRole("alert")).toHaveTextContent(expectedMessage);

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(
      await screen.findByRole("link", { name: "https://alex-popescu.ourdomain.com" }),
    ).toBeInTheDocument();
    expect(publishWebsite).toHaveBeenCalledTimes(2);
    expect(publishWebsite).toHaveBeenNthCalledWith(
      2,
      "website-456",
      { slug: "alex-popescu" },
      expect.any(Object),
    );
  });

  it("handles 200 PUBLISHED immediately without polling or looking up the job", async () => {
    const user = userEvent.setup();
    const onPublished = vi.fn();
    const writeText = vi.fn<Clipboard["writeText"]>(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const { client, listWebsites, getJob } = makeClient({
      publishWebsite: async (_websiteId, { slug }) => ({
        websiteId: "website-456",
        slug,
        status: "PUBLISHED",
        url: `https://${slug}.ourdomain.com`,
      }),
    });

    renderDialog(client, { onPublished });
    await user.type(slugInput(), "alex-popescu");
    await user.click(publishButton());

    const liveLink = await screen.findByRole("link", {
      name: "https://alex-popescu.ourdomain.com",
    });
    expect(liveLink).toHaveAttribute("href", "https://alex-popescu.ourdomain.com");
    expect(onPublished).toHaveBeenCalledWith({
      slug: "alex-popescu",
      url: "https://alex-popescu.ourdomain.com",
    });
    expect(listWebsites).not.toHaveBeenCalled();
    expect(getJob).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("https://alex-popescu.ourdomain.com");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("disables Submit while sending and sends only one request on double click", async () => {
    const user = userEvent.setup();
    let resolvePublish!: (value: PublishResponse) => void;
    const { client, publishWebsite } = makeClient({
      publishWebsite: () =>
        new Promise<PublishResponse>((resolve) => {
          resolvePublish = resolve;
        }),
    });

    renderDialog(client);
    await user.type(slugInput(), "alex-popescu");

    const submit = publishButton();
    const firstClick = user.click(submit);
    const secondClick = user.click(submit);
    await Promise.all([firstClick, secondClick]);

    expect(publishWebsite).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", { name: /Publish/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Publish/ })).toHaveAttribute("aria-busy", "true");
    expect(slugInput()).toBeDisabled();

    resolvePublish({
      websiteId: "website-456",
      slug: "alex-popescu",
      status: "PUBLISHED",
      url: "https://alex-popescu.ourdomain.com",
    });

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: "https://alex-popescu.ourdomain.com" }),
      ).toBeInTheDocument(),
    );
  });

  it("closes on Escape when idle, but not while submitting", async () => {
    const user = userEvent.setup();
    let resolvePublish!: (value: PublishResponse) => void;
    const { client } = makeClient({
      publishWebsite: () =>
        new Promise<PublishResponse>((resolve) => {
          resolvePublish = resolve;
        }),
    });

    const { onClose, unmount } = renderDialog(client);
    await user.type(slugInput(), "alex-popescu");
    await user.click(publishButton());

    await user.keyboard("{Escape}");
    expect(onClose).not.toHaveBeenCalled();

    resolvePublish({
      websiteId: "website-456",
      slug: "alex-popescu",
      status: "PUBLISHED",
      url: "https://alex-popescu.ourdomain.com",
    });
    await screen.findByRole("button", { name: "Done" });

    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
    unmount();
  });

  it("traps Tab and Shift+Tab focus inside the dialog", async () => {
    const user = userEvent.setup();
    const { client } = makeClient();
    renderDialog(client);

    const input = slugInput();
    const cancel = screen.getByRole("button", { name: "Cancel" });
    const publish = publishButton();

    expect(input).toHaveFocus();

    await user.tab();
    expect(cancel).toHaveFocus();

    await user.tab();
    expect(publish).toHaveFocus();

    await user.tab();
    expect(input).toHaveFocus();

    await user.tab({ shift: true });
    expect(publish).toHaveFocus();
  });
});

describe("PublishDialog async polling (fake timers)", () => {
  const advance = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("polls after 202 (PUBLISHING -> PUBLISHED), shows the live URL, and stops polling", async () => {
    const onPublished = vi.fn();
    const { client, publishWebsite, listWebsites, getJob } = makeClient();
    getJob.mockResolvedValueOnce(jobResponse("PUBLISHING")).mockResolvedValueOnce(
      jobResponse("PUBLISHED", {
        slug: "alex-popescu",
        url: "https://alex-popescu.ourdomain.com",
      }),
    );

    renderDialog(client, { initialJobId: "job-456", onPublished });
    fireEvent.change(slugInput(), { target: { value: "alex-popescu" } });
    fireEvent.click(publishButton());
    await advance();

    expect(publishWebsite).toHaveBeenCalledOnce();
    expect(listWebsites).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Publishing...");
    expect(getJob).not.toHaveBeenCalled();

    await advance(2_999);
    expect(getJob).not.toHaveBeenCalled();

    await advance(1);
    expect(getJob).toHaveBeenCalledTimes(1);
    expect(getJob).toHaveBeenCalledWith("job-456", expect.any(Object));
    expect(screen.getByRole("status")).toHaveTextContent("Publishing...");

    await advance(3_000);
    expect(getJob).toHaveBeenCalledTimes(2);
    expect(
      screen.getByRole("link", { name: "https://alex-popescu.ourdomain.com" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(onPublished).toHaveBeenCalledWith({
      slug: "alex-popescu",
      url: "https://alex-popescu.ourdomain.com",
    });

    await advance(5 * 60_000);
    expect(getJob).toHaveBeenCalledTimes(2);
  });

  it("looks up jobId via GET /api/websites when initialJobId is missing (direct open)", async () => {
    const { client, listWebsites, getJob } = makeClient({
      getJob: async () =>
        jobResponse("PUBLISHED", {
          slug: "direct-open",
          url: "https://direct-open.ourdomain.com",
        }),
    });

    renderDialog(client);
    fireEvent.change(slugInput(), { target: { value: "direct-open" } });
    fireEvent.click(publishButton());
    await advance();

    expect(listWebsites).toHaveBeenCalledOnce();
    expect(screen.getByRole("status")).toHaveTextContent("Publishing...");

    await advance(3_000);
    expect(getJob).toHaveBeenCalledWith("job-456", expect.any(Object));
    expect(
      screen.getByRole("link", { name: "https://direct-open.ourdomain.com" }),
    ).toBeInTheDocument();
  });

  it("backs off polling from 3 s to 10 s after one minute", async () => {
    const { client, getJob } = makeClient({
      getJob: async () => jobResponse("PUBLISHING"),
    });

    renderDialog(client, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "slow-publish" } });
    fireEvent.click(publishButton());
    await advance();

    // Polls at 3, 6, 9, ..., 60 s -> 20 calls by 60_000 ms.
    await advance(60_000);
    expect(getJob).toHaveBeenCalledTimes(20);

    await advance(9_999);
    expect(getJob).toHaveBeenCalledTimes(20);

    await advance(1);
    expect(getJob).toHaveBeenCalledTimes(21);
  });

  it("keeps polling through transient poll errors and clears the banner on PUBLISHED", async () => {
    const { client, getJob } = makeClient();
    getJob
      .mockRejectedValueOnce(new NetworkError(new TypeError("offline")))
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          code: "INTERNAL_ERROR",
          message: "Temporary error",
          requestId: "req-poll-500",
        }),
      )
      .mockResolvedValueOnce(
        jobResponse("PUBLISHED", {
          slug: "recovered-site",
          url: "https://recovered-site.ourdomain.com",
        }),
      );

    renderDialog(client, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "recovered-site" } });
    fireEvent.click(publishButton());
    await advance();

    await advance(3_000);
    expect(screen.getByRole("alert")).toHaveTextContent("We'll keep trying.");

    await advance(3_000);
    expect(screen.getByRole("alert")).toHaveTextContent("req-poll-500");

    await advance(3_000);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "https://recovered-site.ourdomain.com" }),
    ).toBeInTheDocument();
  });

  it("handles publish failure back to PREVIEW_READY inline and invokes onPublishFailed when provided", async () => {
    const { client, getJob } = makeClient();
    getJob.mockResolvedValueOnce(
      jobResponse("PREVIEW_READY", {
        error: {
          code: "PUBLISH_ASSET_ERROR",
          message: "We couldn't upload the assets.",
          stage: "WEBSITE_PUBLISHING",
          retryable: true,
        },
      }),
    );

    renderDialog(client, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "retry-slug" } });
    fireEvent.click(publishButton());
    await advance();

    await advance(3_000);
    expect(screen.getByRole("alert")).toHaveTextContent("Publishing failed, your draft is safe.");
    await advance(5 * 60_000);
    expect(getJob).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(slugInput()).toHaveValue("retry-slug");

    const onPublishFailed = vi.fn();
    getJob.mockResolvedValueOnce(jobResponse("PREVIEW_READY"));
    renderDialog(client, { initialJobId: "job-456", onPublishFailed });
    fireEvent.change(screen.getAllByLabelText("Site address")[1] as HTMLInputElement, {
      target: { value: "second-try" },
    });
    fireEvent.click(screen.getAllByRole("button", { name: /^Publish$/ })[1] as HTMLButtonElement);
    await advance();
    await advance(3_000);

    expect(onPublishFailed).toHaveBeenCalledWith({
      slug: "second-try",
      message: "Publishing failed, your draft is safe.",
      detail: null,
    });
  });

  it("aborts in-flight poll requests and stops scheduling when unmounted", async () => {
    let signal: AbortSignal | undefined;
    const { client, getJob } = makeClient({
      getJob: (_jobId, options) => {
        signal = options?.signal;
        return new Promise(() => undefined);
      },
    });

    const first = renderDialog(client, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "unmount-in-flight" } });
    fireEvent.click(publishButton());
    await advance();

    await advance(3_000);
    expect(getJob).toHaveBeenCalledTimes(1);
    first.unmount();
    expect(signal?.aborted).toBe(true);
    await advance(60_000);
    expect(getJob).toHaveBeenCalledTimes(1);

    const getJobScheduled = vi.fn<PublishClient["getJob"]>(async () => jobResponse("PUBLISHING"));
    const secondClient: PublishClient = { ...client, getJob: getJobScheduled };
    const second = renderDialog(secondClient, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "unmount-between" } });
    fireEvent.click(publishButton());
    await advance();

    second.unmount();
    await advance(60_000);
    expect(getJobScheduled).not.toHaveBeenCalled();
  });

  it("keeps the dialog locked and retains focus while Publishing... is running", async () => {
    const { client } = makeClient({
      getJob: () => new Promise(() => undefined),
    });

    const { onClose, unmount } = renderDialog(client, { initialJobId: "job-456" });
    fireEvent.change(slugInput(), { target: { value: "locked-publish" } });
    fireEvent.click(publishButton());
    await advance();

    const dialog = screen.getByRole("dialog");
    expect(screen.getByRole("status")).toHaveTextContent("Publishing...");
    expect(screen.queryByRole("button", { name: "Close" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    expect(dialog).toHaveFocus();

    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();

    fireEvent.keyDown(document, { key: "Tab" });
    expect(dialog).toHaveFocus();
    unmount();
  });

  it("stops polling and reports job failure separately when getJob returns FAILED", async () => {
    const onPublishFailed = vi.fn();
    const { client, getJob } = makeClient();
    getJob.mockResolvedValueOnce(
      jobResponse("FAILED", {
        error: {
          code: "TIMEOUT",
          message: "Publishing timed out.",
          stage: "WEBSITE_PUBLISHING",
          retryable: true,
        },
      }),
    );

    renderDialog(client, { initialJobId: "job-456", onPublishFailed });
    fireEvent.change(slugInput(), { target: { value: "timed-out-site" } });
    fireEvent.click(publishButton());
    await advance();
    await advance(3_000);

    expect(onPublishFailed).not.toHaveBeenCalled();
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      "Publishing stopped because the job failed. Publishing timed out.",
    );
    expect(alert).not.toHaveTextContent("your draft is safe");
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();

    await advance(5 * 60_000);
    expect(getJob).toHaveBeenCalledTimes(1);
  });
});
