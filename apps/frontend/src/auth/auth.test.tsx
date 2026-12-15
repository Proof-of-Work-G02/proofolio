import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router";
import { AuthProvider, useAuth } from "./AuthProvider.tsx";
import { createAuthClient } from "./client.ts";
import { RETURN_TO_KEY } from "./returnTo.ts";
import { routes } from "../routes.tsx";
import { config } from "../config.ts";
import { errorResponse, scenarioHandlers } from "../api/mocks/handlers.ts";
import { server, setupMockServer } from "../test/mockServer.ts";

setupMockServer();

const AUTH_ME = `${config.apiOrigin}/auth/me`;
const AUTH_LOGOUT = `${config.apiOrigin}/auth/logout`;

function RefreshControl() {
  const { refresh } = useAuth();
  return (
    <button type="button" onClick={() => void refresh()}>
      Complete mocked login
    </button>
  );
}

function renderApp(path: string, fetcher?: typeof fetch) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createAuthClient({
    origin: config.apiOrigin,
    ...(fetcher === undefined ? {} : { fetch: fetcher }),
  });
  render(
    <AuthProvider client={client}>
      <RouterProvider router={router} />
      <RefreshControl />
    </AuthProvider>,
  );
  return router;
}

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

describe("authentication routes", () => {
  it("redirects signed-out visitors from /new to /login and remembers the target", async () => {
    server.use(http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in.")));
    const router = renderApp("/new");

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBe("/new");
    expect(localStorage.length).toBe(0);
  });

  it("returns to the protected URL after a mocked login", async () => {
    let checks = 0;
    server.use(
      http.get(AUTH_ME, () => {
        checks += 1;
        if (checks === 1) {
          return errorResponse(401, "UNAUTHENTICATED", "Please sign in.");
        }
        return HttpResponse.json({ user: {}, csrfToken: "mock-csrf-token" });
      }),
    );
    const user = userEvent.setup();
    const router = renderApp("/new");

    await screen.findByRole("heading", { name: "Sign in" });
    await user.click(screen.getByRole("button", { name: "Complete mocked login" }));

    expect(await screen.findByRole("heading", { name: "Create your website" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/new");
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it("returns from the OAuth callback landing page to the saved protected URL", async () => {
    sessionStorage.setItem(RETURN_TO_KEY, "/jobs/job-123?tab=overview#tasks");
    const router = renderApp("/new");

    await waitFor(() => {
      expect(router.state.location.pathname).toBe("/jobs/job-123");
      expect(router.state.location.search).toBe("?tab=overview");
      expect(router.state.location.hash).toBe("#tasks");
    });
    expect(
      await screen.findByRole("heading", { name: "Building your website" }),
    ).toBeInTheDocument();
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBeNull();
  });

  it("lands on /sites after sign-in without a saved return path (FE-34)", async () => {
    server.use(...scenarioHandlers.unauthenticated);
    const user = userEvent.setup();
    const router = renderApp("/login");

    await screen.findByRole("heading", { name: "Sign in" });
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBeNull();
    await user.click(screen.getByRole("button", { name: "Continue with demo account" }));

    expect(await screen.findByRole("heading", { level: 1, name: "My sites" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/sites");
  });

  it("uses the local test-login endpoint for the demo account", async () => {
    const fetcher = vi.fn<typeof fetch>((input, init) => globalThis.fetch(input, init));
    server.use(...scenarioHandlers.unauthenticated);
    const user = userEvent.setup();
    const router = renderApp("/login", fetcher);

    await screen.findByRole("heading", { name: "Sign in" });
    await user.click(screen.getByRole("button", { name: "Continue with demo account" }));

    expect(await screen.findByRole("heading", { name: "My sites" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/sites");
    expect(
      fetcher.mock.calls.find(([input]) => input === `${config.apiOrigin}/auth/test-login`)?.[1],
    ).toMatchObject({ method: "POST", credentials: "include" });
  });

  it("keeps Google and GitHub sign-in disabled when the build flags are off", async () => {
    server.use(http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in.")));
    renderApp("/login");

    await screen.findByRole("heading", { name: "Sign in" });
    for (const provider of ["Google", "GitHub"]) {
      const button = screen.getByRole("button", { name: new RegExp(`Continue with ${provider}`) });
      expect(button).toBeDisabled();
      expect(button).toHaveTextContent("Not configured in this environment");
      expect(screen.queryByRole("link", { name: `Continue with ${provider}` })).toBeNull();
    }
  });

  it("sends the CSRF token on logout and clears auth state", async () => {
    const seen: { csrfToken: string | null } = { csrfToken: null };
    const fetcher = vi.fn<typeof fetch>((input, init) => globalThis.fetch(input, init));
    server.use(
      http.post(AUTH_LOGOUT, ({ request }) => {
        seen.csrfToken = request.headers.get("X-CSRF-Token");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const user = userEvent.setup();
    const router = renderApp("/new", fetcher);

    await screen.findByRole("heading", { name: "Create your website" });
    await user.click(screen.getByRole("button", { name: "Sign out" }));

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(seen).toEqual({ csrfToken: "mock-csrf-token" });
    expect(fetcher.mock.calls.find(([input]) => input === AUTH_LOGOUT)?.[1]?.credentials).toBe(
      "include",
    );
    expect(localStorage.length).toBe(0);
  });

  it("shows a safe message for OAuth errors", async () => {
    server.use(http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in.")));
    renderApp("/login?error=provider_detail");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We couldn't complete sign in. Please try again.",
    );
  });
});
