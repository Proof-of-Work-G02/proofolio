import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { AuthProvider } from "../auth/AuthProvider.tsx";
import { createAuthClient } from "../auth/client.ts";
import { config } from "../config.ts";
import { errorResponse } from "../api/mocks/handlers.ts";
import { http } from "msw";
import { server, setupMockServer } from "../test/mockServer.ts";
import { LoginPage, type LoginPageProps } from "./LoginPage.tsx";

setupMockServer();

function renderLogin(props: LoginPageProps, path = "/login") {
  server.use(
    http.get(`${config.apiOrigin}/auth/me`, () =>
      errorResponse(401, "UNAUTHENTICATED", "Please sign in."),
    ),
  );
  const router = createMemoryRouter([{ path: "/login", element: <LoginPage {...props} /> }], {
    initialEntries: [path],
  });
  render(
    <AuthProvider client={createAuthClient({ origin: config.apiOrigin })}>
      <RouterProvider router={router} />
    </AuthProvider>,
  );
  return router;
}

describe("LoginPage OAuth buttons (FE-36)", () => {
  it("links each enabled provider to its Core /auth/{provider}/start route", async () => {
    renderLogin({ providers: { google: true, github: true } });

    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.getByRole("link", { name: "Continue with Google" })).toHaveAttribute(
      "href",
      `${config.apiOrigin}/auth/google/start`,
    );
    expect(screen.getByRole("link", { name: "Continue with GitHub" })).toHaveAttribute(
      "href",
      `${config.apiOrigin}/auth/github/start`,
    );
    expect(screen.queryByText("Not configured in this environment")).toBeNull();
  });

  it("disables only the provider whose flag is off, and it does not navigate", async () => {
    const user = userEvent.setup();
    const router = renderLogin({ providers: { google: true, github: false } });

    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.getByRole("link", { name: "Continue with Google" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /GitHub/ })).toBeNull();
    const github = screen.getByRole("button", { name: /Continue with GitHub/ });
    expect(github).toBeDisabled();
    expect(github).toHaveAttribute("title", "Not configured in this environment");

    await user.click(github);
    expect(router.state.location.pathname).toBe("/login");
  });

  it("hides the demo login when it is not available", async () => {
    renderLogin({ providers: { google: true, github: true }, showDemoLogin: false });

    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.queryByRole("button", { name: "Continue with demo account" })).toBeNull();
  });

  it("still shows the safe message after a failed OAuth", async () => {
    renderLogin({ providers: { google: true, github: true } }, "/login?error=access_denied");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "We couldn't complete sign in. Please try again.",
    );
    expect(screen.getByRole("link", { name: "Continue with Google" })).toBeInTheDocument();
  });
});
