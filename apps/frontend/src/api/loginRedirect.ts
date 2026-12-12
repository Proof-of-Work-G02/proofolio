import { saveReturnPath } from "../auth/returnTo.ts";

/** The bit of a data router the redirect needs (createBrowserRouter / createMemoryRouter). */
export interface NavigatingRouter {
  state: { location: { pathname: string; search?: string; hash?: string } };
  navigate(to: string, options?: { replace?: boolean }): Promise<void> | void;
}

/**
 * Builds the `onUnauthenticated` handler: a 401 from /api remembers the current destination
 * and sends the user to /login. Does nothing when they are already there, so a 401 on the
 * login page can't loop.
 */
export function createLoginRedirect(router: NavigatingRouter): () => void {
  return () => {
    if (router.state.location.pathname === "/login") return;
    const { pathname, search = "", hash = "" } = router.state.location;
    saveReturnPath(`${pathname}${search}${hash}`);
    void router.navigate("/login", { replace: true });
  };
}
