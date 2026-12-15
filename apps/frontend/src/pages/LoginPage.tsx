import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider.tsx";
import { AuthLoading } from "../auth/AuthLoading.tsx";
import { safeReturnPath, takeReturnPath } from "../auth/returnTo.ts";
import { HOME_PATH } from "../homePath.ts";
import "./LoginPage.css";

export function LoginPage() {
  const { status, error, refresh, loginWithTestUser } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const didRedirect = useRef(false);
  const [isSigningIn, setIsSigningIn] = useState(false);
  const [demoLoginError, setDemoLoginError] = useState<string | null>(null);
  const oauthFailed = new URLSearchParams(location.search).has("error");

  async function signInWithTestUser() {
    setIsSigningIn(true);
    setDemoLoginError(null);
    try {
      await loginWithTestUser();
    } catch (cause) {
      setDemoLoginError(
        cause instanceof Error ? cause.message : "Could not sign in with the demo user.",
      );
    } finally {
      setIsSigningIn(false);
    }
  }

  useEffect(() => {
    if (status !== "authenticated" || didRedirect.current) return;
    didRedirect.current = true;
    const state = location.state;
    const routeTarget =
      typeof state === "object" && state !== null && "from" in state
        ? safeReturnPath(state.from)
        : null;
    navigate(takeReturnPath() ?? routeTarget ?? HOME_PATH, { replace: true });
  }, [location.state, navigate, status]);

  if (status === "loading" || status === "authenticated") return <AuthLoading />;

  if (status === "error") {
    return (
      <section className="login-page">
        <div className="login-card">
          <p className="login-card__eyebrow">Welcome to Proofolio</p>
          <h1>Sign in</h1>
          <p className="login-card__description" role="alert">
            {error}
          </p>
          <button className="login-provider" type="button" onClick={() => void refresh()}>
            Try again
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="login-page">
      <div className="login-card">
        <div className="login-card__brand" aria-hidden="true">
          <img className="login-card__brand-mark" src="/proofolio-mark.png" alt="" />
          <span>Proofolio</span>
        </div>
        <p className="login-card__eyebrow">Your work, thoughtfully presented</p>
        <h1>Sign in</h1>
        <p className="login-card__description">
          Create a portfolio that brings your experience and projects together.
        </p>
        {oauthFailed && (
          <p className="login-card__error" role="alert">
            We couldn't complete sign in. Please try again.
          </p>
        )}
        {demoLoginError && (
          <p className="login-card__error" role="alert">
            {demoLoginError}
          </p>
        )}
        <div className="login-card__providers">
          <button
            className="login-provider"
            type="button"
            disabled={isSigningIn}
            onClick={() => void signInWithTestUser()}
          >
            {isSigningIn ? "Signing in..." : "Continue with demo account"}
          </button>
          <button className="login-provider" type="button" disabled>
            <span className="login-provider__google" aria-hidden="true">
              G
            </span>
            Continue with Google (coming soon)
          </button>
          <button className="login-provider" type="button" disabled>
            <span className="login-provider__github" aria-hidden="true">
              GH
            </span>
            Continue with GitHub (coming soon)
          </button>
        </div>
        <p className="login-card__hint">
          Your Proofolio journey starts here. Your data stays yours.
        </p>
      </div>
    </section>
  );
}
