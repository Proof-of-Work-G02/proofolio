import { useEffect } from "react";
import { Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "./AuthProvider.tsx";
import { AuthLoading } from "./AuthLoading.tsx";
import { saveReturnPath, takeReturnPath } from "./returnTo.ts";

export function ProtectedRoute() {
  const { status, error, refresh } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    if (status === "authenticated") {
      const returnPath = takeReturnPath();
      const currentPath = `${location.pathname}${location.search}${location.hash}`;
      if (returnPath !== null && returnPath !== currentPath) {
        navigate(returnPath, { replace: true });
      }
      return;
    }

    if (status !== "unauthenticated") return;
    const returnPath = `${location.pathname}${location.search}${location.hash}`;
    saveReturnPath(returnPath);
    navigate("/login", { replace: true, state: { from: returnPath } });
  }, [location.hash, location.pathname, location.search, navigate, status]);

  if (status === "authenticated") return <Outlet />;
  if (status === "error") {
    return (
      <section className="auth-check-error" aria-labelledby="auth-check-title">
        <h1 id="auth-check-title">We couldn't check your session</h1>
        <p role="alert">{error}</p>
        <button className="button button--primary" type="button" onClick={() => void refresh()}>
          Try again
        </button>
      </section>
    );
  }
  return <AuthLoading />;
}
