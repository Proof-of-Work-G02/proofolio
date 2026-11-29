import { screen } from "@testing-library/react";
import { renderRoute } from "../test/renderRoute.tsx";

describe("pages", () => {
  it("renders the login page at /login", () => {
    renderRoute("/login");
    expect(screen.getByRole("heading", { level: 1, name: "Sign in" })).toBeInTheDocument();
  });

  it("renders the new website page at /new", () => {
    renderRoute("/new");
    expect(
      screen.getByRole("heading", { level: 1, name: "Create your website" }),
    ).toBeInTheDocument();
  });

  it("renders the job status page at /jobs/:jobId", () => {
    renderRoute("/jobs/job-123");
    expect(screen.getByRole("heading", { level: 1, name: "Job status" })).toBeInTheDocument();
    expect(screen.getByText("Job job-123")).toBeInTheDocument();
  });

  it("renders the website preview page at /websites/:websiteId/preview", () => {
    renderRoute("/websites/site-456/preview");
    expect(screen.getByRole("heading", { level: 1, name: "Website preview" })).toBeInTheDocument();
    expect(screen.getByText("Website site-456")).toBeInTheDocument();
  });

  it("shows the not-found page for unknown URLs", () => {
    renderRoute("/does-not-exist");
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
  });

  it("shows the not-found page for /websites/:websiteId without /preview", () => {
    renderRoute("/websites/site-456");
    expect(screen.getByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
  });

  it("redirects / to /new", () => {
    const router = renderRoute("/");
    expect(router.state.location.pathname).toBe("/new");
  });
});
