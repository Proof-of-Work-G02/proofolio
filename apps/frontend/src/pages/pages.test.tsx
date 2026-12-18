import { act, fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { fixtures } from "../api/mocks/fixtures.ts";
import { errorResponse, scenarioHandlers } from "../api/mocks/handlers.ts";
import { server, setupMockServer } from "../test/mockServer.ts";
import { renderRoute } from "../test/renderRoute.tsx";
import { config } from "../config.ts";

setupMockServer();

const AUTH_ME = `${config.apiOrigin}/auth/me`;

describe("pages", () => {
  it("renders the login page at /login", async () => {
    server.use(http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in.")));
    renderRoute("/login");
    expect(await screen.findByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
    expect(document.querySelector(".page-layout--login")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Proofolio" }).querySelector("img")).toHaveAttribute(
      "src",
      "/proofolio-mark.png",
    );
  });

  it("renders the new website page at /new", async () => {
    renderRoute("/new");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Create your website" }),
    ).toBeInTheDocument();
  });

  it("submits the source form at /new and goes to the job's progress page", async () => {
    const user = userEvent.setup();
    const router = renderRoute("/new");
    await user.upload(
      await screen.findByLabelText("Your CV"),
      new File(["%PDF-1.7"], "cv.pdf", { type: "application/pdf" }),
    );
    await user.click(screen.getByRole("button", { name: "Next: choose a design" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Choose your design" }),
    ).toBeInTheDocument();
    await user.click(await screen.findByRole("radio", { name: "Classic" }));
    await user.click(screen.getByRole("button", { name: "Build my site" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Building your website" }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/jobs/job-456");
  });

  it("renders the job progress page at /jobs/:jobId", async () => {
    renderRoute("/jobs/job-123");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Building your website" }),
    ).toBeInTheDocument();
    // The default mock answers the contract example, a PUBLISHED job.
    expect(await screen.findByText("Your website is live.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open preview" })).toHaveAttribute(
      "href",
      "/websites/website-456/preview",
    );
  });

  it("shows a not-found message at /jobs/:jobId for an unknown job", async () => {
    server.use(...scenarioHandlers["not-found"]);
    renderRoute("/jobs/nope");
    expect(await screen.findByText(/We couldn't find this job/)).toBeInTheDocument();
  });

  it("renders the website preview page at /websites/:websiteId/preview", async () => {
    renderRoute("/websites/site-456/preview");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Preview your website" }),
    ).toBeInTheDocument();
    expect(await screen.findByTitle("Website preview")).toHaveAttribute("sandbox", "");
    expect(document.querySelector(".page-layout--wide")).toBeInTheDocument();
  });

  it("lets the user leave the preview without publishing", async () => {
    renderRoute("/websites/site-456/preview");
    expect(await screen.findByRole("link", { name: /Back to my sites/ })).toHaveAttribute(
      "href",
      "/sites",
    );
  });

  it("shows a not-found message at /websites/:websiteId/preview for an unknown website", async () => {
    server.use(...scenarioHandlers["not-found"]);
    renderRoute("/websites/nope/preview");
    expect(await screen.findByText(/We couldn't find this website/)).toBeInTheDocument();
  });

  it("shows the not-found page for unknown URLs", async () => {
    renderRoute("/does-not-exist");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
  });

  it("shows the not-found page for /websites/:websiteId without /preview", async () => {
    renderRoute("/websites/site-456");
    expect(
      await screen.findByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
  });

  it("redirects / to /sites", async () => {
    const router = renderRoute("/");
    await screen.findByRole("heading", { level: 1, name: "My sites" });
    expect(router.state.location.pathname).toBe("/sites");
  });

  it("renders My sites at /sites with the published sites in the header menu", async () => {
    renderRoute("/sites");
    expect(await screen.findByRole("heading", { level: 1, name: "My sites" })).toBeInTheDocument();
    // The default mock answers the contract example, one PUBLISHED site.
    expect(
      await screen.findByRole("link", { name: /https:\/\/alex-popescu\.ourdomain\.com/ }),
    ).toBeInTheDocument();
    const menuButton = screen.getByRole("button", { name: /My sites/ });
    await screen.findByText(
      (_, node) => node?.className === "my-sites-menu__count" && node.textContent === "1 published",
    );
    fireEvent.click(menuButton);
    expect(menuButton).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("link", { name: /^alex-popescu\.ourdomain\.com/ })).toHaveAttribute(
      "href",
      "https://alex-popescu.ourdomain.com",
    );
    expect(screen.getByRole("link", { name: "Manage all sites" })).toHaveAttribute(
      "href",
      "/sites",
    );
  });

  it("shows the empty state at /sites and starts the upload flow from it", async () => {
    const user = userEvent.setup();
    server.use(...scenarioHandlers["my-sites-empty"]);
    const router = renderRoute("/sites");
    await user.click(await screen.findByRole("link", { name: "Create your site" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Create your website" }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/new");
  });

  it("opens a PUBLISH_FAILED site's preview from /sites with a retry notice and its address", async () => {
    const user = userEvent.setup();
    server.use(...scenarioHandlers["my-sites-all-statuses"]);
    const router = renderRoute("/sites");
    await user.click(await screen.findByRole("link", { name: "Open preview and retry" }));
    await screen.findByTitle("Website preview");
    expect(router.state.location.pathname).toBe("/websites/website-publish-failed/preview");
    expect(screen.getByRole("alert")).toHaveTextContent("Your last publish didn't finish.");

    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText("Site address")).toHaveValue("alex-retry");
  });

  it("looks up jobId on direct preview open, publishes via 202 polling, and shows the live URL", async () => {
    let websitesCalls = 0;
    server.events.on("request:start", ({ request }) => {
      if (new URL(request.url).pathname === "/api/websites") websitesCalls += 1;
    });

    renderRoute("/websites/website-456/preview");
    await screen.findByTitle("Website preview");
    // The header's My sites menu loads the list once per page; count only what publish adds.
    const before = websitesCalls;

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    try {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
      fireEvent.change(screen.getByLabelText("Site address"), {
        target: { value: "alex-direct" },
      });
      fireEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: /^Publish$/ }),
      );

      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(websitesCalls - before).toBe(1);
      expect(screen.getByRole("status")).toHaveTextContent("Publishing...");

      await act(() => vi.advanceTimersByTimeAsync(3_000));
      expect(screen.getByRole("status")).toHaveTextContent("Publishing...");

      await act(() => vi.advanceTimersByTimeAsync(3_000));
      expect(
        screen.getByRole("link", { name: "https://alex-direct.ourdomain.com" }),
      ).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
      // The header's My sites count loads the list again, so the new site is counted.
      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(websitesCalls - before).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("uses the jobId handed over from /jobs/:jobId without calling GET /api/websites", async () => {
    const user = userEvent.setup();
    let websitesCalls = 0;
    server.events.on("request:start", ({ request }) => {
      if (new URL(request.url).pathname === "/api/websites") websitesCalls += 1;
    });
    server.use(
      http.get(
        `${config.apiBaseUrl}/jobs/job-456`,
        () => HttpResponse.json({ ...fixtures.jobStatusResponse, status: "PREVIEW_READY" }),
        { once: true },
      ),
    );

    renderRoute("/jobs/job-456");
    await user.click(await screen.findByRole("link", { name: "Open preview" }));
    await screen.findByTitle("Website preview");
    const before = websitesCalls;

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    try {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
      fireEvent.change(screen.getByLabelText("Site address"), {
        target: { value: "alex-handed" },
      });
      fireEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: /^Publish$/ }),
      );

      await act(() => vi.advanceTimersByTimeAsync(0));
      expect(websitesCalls - before).toBe(0);

      // Polling goes straight to GET /api/jobs/job-456 -> PUBLISHING -> PUBLISHED.
      await act(() => vi.advanceTimersByTimeAsync(3_000));
      await act(() => vi.advanceTimersByTimeAsync(3_000));
      expect(
        screen.getByRole("link", { name: "https://alex-handed.ourdomain.com" }),
      ).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("returns to the preview with a Try again banner when publishing fails", async () => {
    server.use(...scenarioHandlers["publish-failed"]);
    renderRoute("/websites/website-456/preview");
    await screen.findByTitle("Website preview");

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    try {
      fireEvent.click(screen.getByRole("button", { name: "Publish" }));
      fireEvent.change(screen.getByLabelText("Site address"), {
        target: { value: "failing-slug" },
      });
      fireEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: /^Publish$/ }),
      );

      await act(() => vi.advanceTimersByTimeAsync(0));
      await act(() => vi.advanceTimersByTimeAsync(3_000));
      await act(() => vi.advanceTimersByTimeAsync(3_000));

      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(screen.getByRole("alert")).toHaveTextContent("Publishing failed, your draft is safe.");

      fireEvent.click(screen.getByRole("button", { name: "Try again" }));
      expect(screen.getByRole("dialog")).toBeInTheDocument();
      expect(screen.getByLabelText("Site address")).toHaveValue("failing-slug");
    } finally {
      vi.useRealTimers();
    }
  });
});
