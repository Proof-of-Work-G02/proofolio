import { Link, Outlet, useLocation } from "react-router";
import { HOME_PATH } from "../homePath.ts";
import { useAuth } from "../auth/AuthProvider.tsx";
import { MySitesMenu } from "./MySitesMenu.tsx";
import { PageLayout } from "./PageLayout.tsx";

export function Layout() {
  const { pathname } = useLocation();
  const className = layoutClass(pathname);
  const { status, logout, logoutError, isLoggingOut } = useAuth();
  const logoutAction =
    status === "authenticated" ? (
      <div className="page-layout__logout-actions">
        <MySitesMenu />
        {logoutError && (
          <p className="page-layout__logout-error" role="alert">
            {logoutError}
          </p>
        )}
        <button
          className="button button--secondary"
          type="button"
          disabled={isLoggingOut}
          onClick={() => void logout()}
        >
          {isLoggingOut ? "Signing out..." : "Sign out"}
        </button>
      </div>
    ) : undefined;

  return (
    <PageLayout
      logo={
        <Link className="page-layout__brand" to="/">
          <img className="page-layout__brand-mark" src="/proofolio-mark.png" alt="" />
          <span>Proofolio</span>
        </Link>
      }
      logoutAction={logoutAction}
      {...(className ? { className } : {})}
    >
      <Outlet />
    </PageLayout>
  );
}

/**
 * Sign in, My sites and the new site steps are full-screen scenes;
 * the preview page is wide enough for the desktop frame.
 */
function layoutClass(pathname: string): string | undefined {
  if (pathname === "/login") return "page-layout--login page-layout--scene";
  if (pathname === HOME_PATH || pathname === "/new" || pathname.startsWith("/jobs/")) {
    return "page-layout--scene";
  }
  if (/^\/websites\/[^/]+\/preview$/.test(pathname)) return "page-layout--wide page-layout--scene";
  return undefined;
}
