import type { WebsiteListResponse } from "@proofolio/contract-types";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { ApiError, NetworkError } from "../../api/index.ts";
import { fixtures } from "../../api/mocks/fixtures.ts";
import { MySites } from "./MySites.tsx";
import type { MySitesClient } from "./useMySites.ts";

type Site = WebsiteListResponse["websites"][number];

const allStatuses = fixtures.websiteListAllStatuses.websites;

/** The fixture site with this status. */
function withStatus(status: Site["status"]): Site {
  const found = allStatuses.find((site) => site.status === status);
  if (found === undefined) throw new Error(`no ${status} site in the fixture`);
  return found;
}

/** The card (list item) at `index`, in list order. */
function cardAt(index: number) {
  const item = screen.getAllByRole("listitem")[index];
  if (item === undefined) throw new Error(`no card ${index}`);
  return within(item);
}

/** A client whose listWebsites answers the given lists in order, then repeats the last one. */
function fakeClient(answers: (Site[] | Error)[], templates: "ok" | "fail" = "ok") {
  let index = 0;
  const listWebsites = vi.fn<MySitesClient["listWebsites"]>(() => {
    const answer = answers[Math.min(index, answers.length - 1)];
    index += 1;
    if (answer === undefined) throw new Error("fakeClient needs at least one answer");
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve({ websites: answer });
  });
  const listTemplates = vi.fn<MySitesClient["listTemplates"]>(() =>
    templates === "ok"
      ? Promise.resolve(fixtures.templateListResponse)
      : Promise.reject(new NetworkError(new TypeError("Failed to fetch"))),
  );
  const unpublishWebsite = vi.fn<MySitesClient["unpublishWebsite"]>((websiteId) =>
    Promise.resolve({ websiteId, slug: "alex", status: "PREVIEW_READY" }),
  );
  const deleteWebsite = vi.fn<MySitesClient["deleteWebsite"]>(() => Promise.resolve());
  return { listWebsites, listTemplates, unpublishWebsite, deleteWebsite };
}

function renderSites(client: MySitesClient) {
  return render(
    <MemoryRouter>
      <MySites client={client} />
    </MemoryRouter>,
  );
}

const advance = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));

/** The card (list item) whose heading is `title`. */
function card(title: string) {
  const heading = screen.getByRole("heading", { level: 2, name: title });
  const item = heading.closest("li");
  if (item === null) throw new Error(`no card for ${title}`);
  return within(item);
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
});
afterEach(() => {
  vi.useRealTimers();
});

describe("MySites", () => {
  const live = withStatus("PUBLISHED");
  const button = (name: string) => screen.getByRole("button", { name });
  const click = async (name: string) => {
    fireEvent.click(button(name));
    await advance();
  };

  it("unpublishes a live site and reloads the list", async () => {
    const offline: Site = { ...live, status: "PREVIEW_READY" };
    delete offline.url;
    const client = fakeClient([[live], [offline]]);
    renderSites(client);
    await advance();

    await click("Unpublish");

    expect(client.unpublishWebsite).toHaveBeenCalledWith(live.websiteId);
    expect(screen.getByRole("link", { name: "Open preview" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unpublish" })).not.toBeInTheDocument();
  });

  it("deletes a site only after it is confirmed", async () => {
    const client = fakeClient([[live], []]);
    renderSites(client);
    await advance();

    await click("Delete");
    await click("Cancel");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(client.deleteWebsite).not.toHaveBeenCalled();

    await click("Delete");
    await click("Delete site");
    expect(client.deleteWebsite).toHaveBeenCalledWith(live.websiteId);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "You don't have a site yet" })).toBeInTheDocument();
  });

  it("shows why a change failed", async () => {
    const client = fakeClient([[live]]);
    client.unpublishWebsite.mockRejectedValue(new Error("boom"));
    renderSites(client);
    await advance();

    await click("Unpublish");

    expect(screen.getByRole("alert")).toHaveTextContent("That didn't work");
    expect(button("Unpublish")).toBeEnabled();
  });

  it("offers no changes while a site is being built or published", async () => {
    renderSites(fakeClient([[withStatus("GENERATING"), withStatus("PUBLISHING")]]));
    await advance();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("shows the right action for each website status", async () => {
    renderSites(fakeClient([allStatuses]));
    await advance();

    // Cards without a slug are titled by template name; Classic and Minimal come from listTemplates.
    const cards = screen.getAllByRole("listitem");
    expect(cards).toHaveLength(7);

    const generating = cardAt(0);
    const generationFailed = cardAt(1);
    const previewReady = cardAt(2);
    const unpublished = cardAt(6);

    expect(generating.getByText("Building")).toBeInTheDocument();
    expect(generating.getByRole("link", { name: "View progress" })).toHaveAttribute(
      "href",
      "/jobs/job-generating",
    );
    expect(generating.getAllByText("Minimal")[0]).toBeInTheDocument();

    expect(generationFailed.getByText("Build failed")).toBeInTheDocument();
    expect(generationFailed.getByRole("link", { name: "See what went wrong" })).toHaveAttribute(
      "href",
      "/jobs/job-generation-failed",
    );

    expect(previewReady.getByText("Ready to preview")).toBeInTheDocument();
    expect(previewReady.getByRole("link", { name: "Open preview" })).toHaveAttribute(
      "href",
      "/websites/website-preview-ready/preview",
    );

    const publishing = card("alex-publishing");
    expect(publishing.getByText("Publishing")).toBeInTheDocument();
    expect(publishing.getByRole("status")).toHaveTextContent("Publishing your site…");
    expect(publishing.queryByRole("link")).not.toBeInTheDocument();

    const publishFailed = card("alex-retry");
    expect(publishFailed.getByText("Publish failed")).toBeInTheDocument();
    expect(publishFailed.getByRole("link", { name: "Open preview and retry" })).toHaveAttribute(
      "href",
      "/websites/website-publish-failed/preview",
    );

    const published = card("alex-popescu");
    expect(published.getByText("Live")).toBeInTheDocument();
    const live = published.getByRole("link", { name: /https:\/\/alex-popescu\.ourdomain\.com/ });
    expect(live).toHaveAttribute("href", "https://alex-popescu.ourdomain.com");
    expect(live).toHaveAttribute("target", "_blank");
    expect(live).toHaveAttribute("rel", "noopener noreferrer");

    expect(unpublished.getByText("Offline")).toBeInTheDocument();
    expect(unpublished.queryByRole("link")).not.toBeInTheDocument();
  });

  it("conveys status in text, not by colour alone, and shows the last update", async () => {
    renderSites(fakeClient([[withStatus("PUBLISHED")]]));
    await advance();
    const published = card("alex-popescu");
    // The badge reads "Status: Live" to screen readers.
    expect(published.getByText("Status:")).toHaveClass("visually-hidden");
    expect(published.getByText("Live")).toBeInTheDocument();
    expect(published.getByText("Classic")).toBeInTheDocument();
    expect(published.getByRole("time")).toHaveAttribute("datetime", "2026-11-17T14:35:00Z");
  });

  it("ties repeated action links to their card's title for screen readers", async () => {
    renderSites(fakeClient([allStatuses]));
    await advance();
    const link = card("alex-retry").getByRole("link", { name: "Open preview and retry" });
    expect(link).toHaveAccessibleDescription("alex-retry");
  });

  it("shows the empty state with a Create your site link for a new user", async () => {
    renderSites(fakeClient([[]]));
    await advance();
    expect(
      screen.getByRole("heading", { level: 2, name: "You don't have a site yet" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Create your site" })).toHaveAttribute("href", "/new");
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("polls while a site is PUBLISHING and stops once none is", async () => {
    const publishing = withStatus("PUBLISHING");
    const done: Site = {
      ...publishing,
      status: "PUBLISHED",
      url: "https://alex-publishing.ourdomain.com",
    };
    const client = fakeClient([[publishing], [publishing], [done]]);
    renderSites(client);
    await advance();
    expect(client.listWebsites).toHaveBeenCalledTimes(1);
    expect(client.listTemplates).toHaveBeenCalledTimes(1);

    await advance(3_000);
    expect(client.listWebsites).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("status")).toHaveTextContent("Publishing your site…");

    await advance(3_000);
    expect(client.listWebsites).toHaveBeenCalledTimes(3);
    expect(
      screen.getByRole("link", { name: /https:\/\/alex-publishing\.ourdomain\.com/ }),
    ).toBeInTheDocument();

    await advance(30_000);
    expect(client.listWebsites).toHaveBeenCalledTimes(3);
    // Template names are looked up once, not on every poll.
    expect(client.listTemplates).toHaveBeenCalledTimes(1);
  });

  it("does not poll when no site is PUBLISHING", async () => {
    const client = fakeClient([[withStatus("PREVIEW_READY")]]);
    renderSites(client);
    await advance(30_000);
    expect(client.listWebsites).toHaveBeenCalledTimes(1);
  });

  it("keeps the last list and keeps polling when a poll fails", async () => {
    const publishing = withStatus("PUBLISHING");
    const client = fakeClient([
      [publishing],
      new NetworkError(new TypeError("Failed to fetch")),
      [publishing],
    ]);
    renderSites(client);
    await advance();
    await advance(3_000);
    expect(screen.getByText(/couldn't refresh your sites/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "alex-publishing" })).toBeInTheDocument();
    await advance(3_000);
    expect(client.listWebsites).toHaveBeenCalledTimes(3);
    expect(screen.queryByText(/couldn't refresh your sites/)).not.toBeInTheDocument();
  });

  it("falls back to the template id when the templates can't be loaded", async () => {
    renderSites(fakeClient([[withStatus("PREVIEW_READY")]], "fail"));
    await advance();
    expect(screen.getByRole("heading", { level: 2, name: "classic" })).toBeInTheDocument();
  });

  it("shows an error with the request id and loads again on Try again", async () => {
    const client = fakeClient([
      new ApiError({
        status: 500,
        code: "INTERNAL_ERROR",
        message: "Something went wrong.",
        requestId: "req-123456",
      }),
      [],
    ]);
    renderSites(client);
    await advance();
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong.");
    expect(screen.getByText("req-123456")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await advance();
    expect(screen.getByRole("link", { name: "Create your site" })).toBeInTheDocument();
  });
});
