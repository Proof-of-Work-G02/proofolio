import type { JobStatus, JobStatusResponse } from "@proofolio/contract-types";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ApiError, NetworkError, type ApiClient } from "../../api/index.ts";
import { JobProgress } from "./JobProgress.tsx";
import { pollDelay } from "./useJobPolling.ts";

type Client = Pick<ApiClient, "getJob" | "retryJob">;

const cvOnly = (status: JobStatusResponse["tasks"][number]["status"] = "PENDING") => [
  { taskId: "task-cv", sourceType: "CV" as const, status },
];

function job(status: JobStatus, extra: Partial<JobStatusResponse> = {}): JobStatusResponse {
  return { jobId: "job-1", status, tasks: cvOnly(), warnings: [], ...extra };
}

/** A client whose getJob answers the given jobs in order, then repeats the last one. */
function fakeClient(
  answers: (JobStatusResponse | Error)[],
  retry?: () => Promise<JobStatusResponse>,
) {
  let index = 0;
  const getJob = vi.fn<Client["getJob"]>(() => {
    const answer = answers[Math.min(index, answers.length - 1)];
    index += 1;
    if (answer === undefined) throw new Error("fakeClient needs at least one answer");
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve(answer);
  });
  const retryJob = vi.fn<Client["retryJob"]>(retry ?? (() => Promise.reject(new Error("unused"))));
  return { getJob, retryJob };
}

function renderProgress(client: Client) {
  return render(
    <MemoryRouter>
      <JobProgress jobId="job-1" client={client} />
    </MemoryRouter>,
  );
}

/** Runs pending promises and timers due within `ms`. */
const advance = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

const status = () => screen.getByRole("status");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
});
afterEach(() => {
  vi.useRealTimers();
});

describe("pollDelay", () => {
  it("polls every 3 seconds for the first minute, then every 10 seconds", () => {
    expect(pollDelay(0)).toBe(3_000);
    expect(pollDelay(59_999)).toBe(3_000);
    expect(pollDelay(60_000)).toBe(10_000);
  });
});

describe("JobProgress", () => {
  it.each<[JobStatus, string]>([
    ["QUEUED", "Waiting to start…"],
    ["PROCESSING", "Reading your sources…"],
    ["AGGREGATING", "Combining what we found…"],
    ["GENERATING", "Generating your website…"],
    ["PUBLISHING", "Publishing your website…"],
  ])("keeps polling every 3 seconds while %s", async (jobStatus, text) => {
    const client = fakeClient([job(jobStatus)]);
    renderProgress(client);
    await advance();
    expect(status()).toHaveTextContent(text);
    expect(client.getJob).toHaveBeenCalledTimes(1);

    await advance(2_999);
    expect(client.getJob).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(client.getJob).toHaveBeenCalledTimes(2);
    await advance(3_000);
    expect(client.getJob).toHaveBeenCalledTimes(3);
  });

  it.each<[JobStatus, string, Partial<JobStatusResponse>]>([
    ["PREVIEW_READY", "Your preview is ready.", { websiteId: "website-1" }],
    [
      "PUBLISHED",
      "Your website is live.",
      { websiteId: "website-1", slug: "alex", url: "https://alex.example.com" },
    ],
    [
      "FAILED",
      "We couldn't build your website.",
      {
        error: {
          code: "SOURCE_UNREADABLE",
          message: "x",
          stage: "CV_EXTRACTION",
          retryable: false,
        },
      },
    ],
  ])("stops polling at %s", async (jobStatus, text, extra) => {
    const client = fakeClient([job("PROCESSING"), job(jobStatus, extra)]);
    renderProgress(client);
    await advance();
    await advance(3_000);
    expect(status()).toHaveTextContent(text);
    expect(client.getJob).toHaveBeenCalledTimes(2);

    await advance(5 * 60_000);
    expect(client.getJob).toHaveBeenCalledTimes(2);
  });

  it("backs off to every 10 seconds after a minute", async () => {
    const client = fakeClient([job("PROCESSING")]);
    renderProgress(client);
    await advance();
    // Requests at 0, 3, 6 … 57 and 60 seconds: 21 in the first minute.
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(21);
    await advance(9_999);
    expect(client.getJob).toHaveBeenCalledTimes(21);
    await advance(1);
    expect(client.getJob).toHaveBeenCalledTimes(22);
  });

  it("walks a CV-only job to the preview and shows only the CV row", async () => {
    const client = fakeClient([
      job("QUEUED"),
      job("PROCESSING"),
      job("AGGREGATING", { tasks: cvOnly("COMPLETED") }),
      job("GENERATING", { tasks: cvOnly("COMPLETED") }),
      job("PREVIEW_READY", { tasks: cvOnly("COMPLETED"), websiteId: "website-1" }),
    ]);
    renderProgress(client);
    await advance();
    const sources = () => within(screen.getByRole("list", { name: "Your sources" }));
    expect(sources().getAllByRole("listitem")).toHaveLength(1);
    expect(sources().getByText(/CV \(waiting\)/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open preview" })).not.toBeInTheDocument();

    await advance(3_000);
    expect(sources().getByText(/CV \(in progress\)/)).toBeInTheDocument();
    await advance(9_000);
    expect(sources().getByText(/CV \(imported\)/)).toBeInTheDocument();
    expect(sources().getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Open preview" })).toHaveAttribute(
      "href",
      "/websites/website-1/preview",
    );
    expect(screen.queryByRole("list", { name: "Skipped sources" })).not.toBeInTheDocument();
  });

  it("shows a failed optional source's warning from warnings[] while the job goes on", async () => {
    const tasks: JobStatusResponse["tasks"] = [
      { taskId: "t-li", sourceType: "LINKEDIN", status: "FAILED" },
      { taskId: "t-cv", sourceType: "CV", status: "COMPLETED" },
      { taskId: "t-gh", sourceType: "GITHUB", status: "FAILED" },
    ];
    const client = fakeClient([
      job("PROCESSING", {
        tasks,
        warnings: [
          { sourceType: "GITHUB", errorCode: "SOURCE_NOT_FOUND", message: "raw server text" },
        ],
      }),
    ]);
    renderProgress(client);
    await advance();

    const rows = within(screen.getByRole("list", { name: "Your sources" })).getAllByRole(
      "listitem",
    );
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("CV (imported)"),
      expect.stringContaining("GitHub (not imported)"),
      expect.stringContaining("LinkedIn (not imported)"),
    ]);
    // Only what warnings[] says is shown; the failed LinkedIn task has no warning yet.
    const warnings = within(screen.getByRole("list", { name: "Skipped sources" })).getAllByRole(
      "listitem",
    );
    expect(warnings).toHaveLength(1);
    expect(warnings[0]).toHaveTextContent(
      "We couldn't find that GitHub profile. Your site is built without it.",
    );
    expect(screen.queryByText("raw server text")).not.toBeInTheDocument();
    expect(status()).toHaveTextContent("Reading your sources…");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await advance(3_000);
    expect(client.getJob).toHaveBeenCalledTimes(2);
  });

  it("on a retryable failure shows a safe message and Retry, which restarts polling", async () => {
    const failed = job("FAILED", {
      tasks: cvOnly("FAILED"),
      error: {
        code: "STORAGE_ERROR",
        message: "Traceback: boto3 exploded",
        stage: "CV_EXTRACTION",
        retryable: true,
      },
    });
    const client = fakeClient(
      [failed, job("PROCESSING"), job("PREVIEW_READY", { websiteId: "w" })],
      () => Promise.resolve(job("PROCESSING")),
    );
    renderProgress(client);
    await advance();

    expect(screen.getByRole("alert")).toHaveTextContent(
      "We couldn't process your CV. This looks like a temporary problem. You can try again.",
    );
    expect(screen.queryByText(/Traceback/)).not.toBeInTheDocument();
    expect(screen.getByText("job-1")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Start over" })).not.toBeInTheDocument();
    await advance(30_000);
    expect(client.getJob).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await advance();
    expect(client.retryJob).toHaveBeenCalledWith("job-1", expect.anything());
    expect(status()).toHaveTextContent("Reading your sources…");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    expect(client.getJob).toHaveBeenCalledTimes(2);

    await advance(3_000);
    expect(client.getJob).toHaveBeenCalledTimes(3);
    expect(status()).toHaveTextContent("Your preview is ready.");
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(3);
  });

  it("on a failure that is not retryable offers Start over instead of Retry", async () => {
    const client = fakeClient([
      job("FAILED", {
        tasks: cvOnly("FAILED"),
        error: {
          code: "SOURCE_UNREADABLE",
          message: "x",
          stage: "CV_EXTRACTION",
          retryable: false,
        },
      }),
    ]);
    renderProgress(client);
    await advance();
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn't read your CV.");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Start over" })).toHaveAttribute("href", "/new");
  });

  it("when the retry answers 409 JOB_NOT_RETRYABLE, says so and shows the current job", async () => {
    const failed = job("FAILED", {
      tasks: cvOnly("FAILED"),
      error: { code: "TIMEOUT", message: "x", stage: "CV_EXTRACTION", retryable: true },
    });
    const client = fakeClient([failed, job("PROCESSING")], () =>
      Promise.reject(
        new ApiError({ status: 409, code: "JOB_NOT_RETRYABLE", message: "x", requestId: "req-9" }),
      ),
    );
    renderProgress(client);
    await advance();
    expect(screen.getByRole("alert")).toHaveTextContent("It took longer than it should.");

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await advance();
    expect(screen.getByText("This job can't be retried any more.")).toBeInTheDocument();
    expect(screen.getByText("req-9")).toBeInTheDocument();
    expect(client.getJob).toHaveBeenCalledTimes(2);
    expect(status()).toHaveTextContent("Reading your sources…");
  });

  it("shows a not-found message on 404 and stops", async () => {
    const client = fakeClient([
      new ApiError({ status: 404, code: "NOT_FOUND", message: "x", requestId: "req-1" }),
    ]);
    renderProgress(client);
    await advance();
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn't find this job.");
    expect(screen.getByRole("link", { name: "Start a new website" })).toHaveAttribute(
      "href",
      "/new",
    );
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(1);
  });

  it("keeps polling through network and server errors and clears the message on success", async () => {
    const client = fakeClient([
      new NetworkError(new TypeError("offline")),
      new ApiError({ status: 500, code: "INTERNAL_ERROR", message: "x", requestId: "req-5" }),
      job("PROCESSING"),
    ]);
    renderProgress(client);
    await advance();
    expect(screen.getByRole("alert")).toHaveTextContent("We'll keep trying.");
    await advance(3_000);
    expect(screen.getByText("req-5")).toBeInTheDocument();
    await advance(3_000);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(status()).toHaveTextContent("Reading your sources…");
  });

  it("stops on 401 without polling again", async () => {
    const client = fakeClient([
      new ApiError({ status: 401, code: "UNAUTHENTICATED", message: "x", requestId: null }),
    ]);
    renderProgress(client);
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(1);
  });

  it("stops polling and aborts the request when it unmounts", async () => {
    let signal: AbortSignal | undefined;
    const client = fakeClient([job("PROCESSING")]);
    client.getJob.mockImplementationOnce((_id, options) => {
      signal = options?.signal;
      return new Promise(() => undefined);
    });
    const { unmount } = renderProgress(client);
    await advance();
    unmount();
    expect(signal?.aborted).toBe(true);
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(1);
  });

  it("stops scheduling after unmount between polls", async () => {
    const client = fakeClient([job("PROCESSING")]);
    const { unmount } = renderProgress(client);
    await advance();
    unmount();
    await advance(60_000);
    expect(client.getJob).toHaveBeenCalledTimes(1);
  });
});
