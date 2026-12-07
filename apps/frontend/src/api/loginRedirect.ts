/** The bit of a data router the redirect needs (createBrowserRouter / createMemoryRouter). */
export interface NavigatingRouter {
  state: { location: { pathname: string } };
  navigate(to: string, options?: { replace?: boolean }): Promise<void> | void;
}

/**
 * Builds the `onUnauthenticated` handler: a 401 from /api sends the user to /login.
 * Does nothing when they are already there, so a 401 on the login page can't loop.
 * Remembering the page to return to after sign-in is left to FE-23 (login and route guards).
 */
export function createLoginRedirect(router: NavigatingRouter): () => void {
  return () => {
    if (router.state.location.pathname === "/login") return;
    void router.navigate("/login", { replace: true });
  };
}
