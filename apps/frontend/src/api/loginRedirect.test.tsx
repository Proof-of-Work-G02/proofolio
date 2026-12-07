import { http, HttpResponse } from "msw";
import { createMemoryRouter } from "react-router";
import { routes } from "../routes.tsx";
import { server, setupMockServer } from "../test/mockServer.ts";
import { createApiClient } from "./client.ts";
import { createAuthMeCsrfSource } from "./csrf.ts";
import { createLoginRedirect } from "./loginRedirect.ts";
import { scenarioHandlers } from "./mocks/handlers.ts";

setupMockServer();

const API = "http://localhost:8000/api";

function clientFor(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createApiClient({
    baseUrl: API,
    csrf: createAuthMeCsrfSource({ url: "http://localhost:8000/auth/me" }),
    onUnauthenticated: createLoginRedirect(router),
  });
  return { router, client };
}

describe("401 sends the user to /login", () => {
  it("redirects when an /api call answers 401", async () => {
    server.use(...scenarioHandlers.unauthenticated);
    const { router, client } = clientFor("/jobs/job-456");
    await expect(client.getJob("job-456")).rejects.toMatchObject({ code: "UNAUTHENTICATED" });
    expect(router.state.location.pathname).toBe("/login");
  });

  it("does not redirect for a 401 from the CSRF token fetch", async () => {
    server.use(
      http.get("http://localhost:8000/auth/me", () =>
        HttpResponse.json(
          { error: { code: "UNAUTHENTICATED", message: "Please sign in.", requestId: "r" } },
          { status: 401 },
        ),
      ),
    );
    const { router, client } = clientFor("/new");
    await expect(client.publishWebsite("w", { slug: "a" })).rejects.toMatchObject({ status: 401 });
    expect(router.state.location.pathname).toBe("/new");
  });

  it("stays put when already on /login", async () => {
    server.use(...scenarioHandlers.unauthenticated);
    const { router, client } = clientFor("/login");
    const navigate = vi.spyOn(router, "navigate");
    await expect(client.listTemplates()).rejects.toMatchObject({ status: 401 });
    expect(navigate).not.toHaveBeenCalled();
  });
});
