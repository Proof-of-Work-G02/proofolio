import { Link, NavLink, Outlet, useLocation } from "react-router";
import { HOME_PATH } from "../homePath.ts";
import { useAuth } from "../auth/AuthProvider.tsx";
import { PageLayout } from "./PageLayout.tsx";

export function Layout() {
  const { pathname } = useLocation();
  const className = layoutClass(pathname);
  const { status, logout, logoutError, isLoggingOut } = useAuth();
  const logoutAction =
    status === "authenticated" ? (
      <div className="page-layout__logout-actions">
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

  const nav =
    status === "authenticated" ? (
      <NavLink className="page-layout__nav-link" to={HOME_PATH} end>
        My sites
      </NavLink>
    ) : undefined;

  return (
    <PageLayout
      logo={
        <Link className="page-layout__brand" to="/">
          <img className="page-layout__brand-mark" src="/proofolio-mark.png" alt="" />
          <span>Proofolio</span>
        </Link>
      }
      nav={nav}
      logoutAction={logoutAction}
      {...(className ? { className } : {})}
    >
      <Outlet />
    </PageLayout>
  );
}

/** The login page has its own look; the preview page is wide enough for the desktop frame. */
function layoutClass(pathname: string): string | undefined {
  if (pathname === "/login") return "page-layout--login";
  if (/^\/websites\/[^/]+\/preview$/.test(pathname)) return "page-layout--wide";
  return undefined;
}
