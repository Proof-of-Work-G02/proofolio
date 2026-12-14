import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http } from "msw";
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

  it("redirects / to /new", async () => {
    const router = renderRoute("/");
    await screen.findByRole("heading", { level: 1, name: "Create your website" });
    expect(router.state.location.pathname).toBe("/new");
  });
});
