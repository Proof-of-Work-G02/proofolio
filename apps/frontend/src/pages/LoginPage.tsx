import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider.tsx";
import { GitHubIcon, GoogleIcon } from "../components/BrandIcons.tsx";
import { RisingLetters, SceneBackdrop } from "../components/SceneBackdrop.tsx";
import { AuthLoading } from "../auth/AuthLoading.tsx";
import { safeReturnPath, takeReturnPath } from "../auth/returnTo.ts";
import { config } from "../config.ts";
import { HOME_PATH } from "../homePath.ts";
import "./LoginPage.css";

type OAuthProvider = "google" | "github";

const PROVIDERS: readonly { id: OAuthProvider; label: string; Icon: typeof GoogleIcon }[] = [
  { id: "google", label: "Google", Icon: GoogleIcon },
  { id: "github", label: "GitHub", Icon: GitHubIcon },
];

export interface LoginPageProps {
  /** Which OAuth buttons are enabled. Defaults to the build flags in `config`. */
  providers?: Readonly<Record<OAuthProvider, boolean>>;
  /** Show the local demo login. Defaults to dev server or mock mode only. */
  showDemoLogin?: boolean;
}

export function LoginPage({
  providers = config.authProviders,
  showDemoLogin = config.showDemoLogin,
}: LoginPageProps = {}) {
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
        <SceneBackdrop word="Proofolio" />
        <div className="login-card">
          <p className="login-card__eyebrow">Welcome to Proofolio</p>
          <h1>Sign in</h1>
          <p className="login-card__description" role="alert">
            {error}
          </p>
          <button className="scene-button" type="button" onClick={() => void refresh()}>
            Try again
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="login-page">
      <SceneBackdrop word="Proofolio" />

      <div className="login-hero">
        <p className="scene-eyebrow" aria-hidden="true">
          <span className="scene-eyebrow__star">✱</span>
          <span>Portfolio builder</span>
          <span className="scene-eyebrow__rule" />
          <span>CV to site</span>
        </p>
        <p className="login-hero__title" aria-label="Your work, proven.">
          <span className="login-hero__line">
            <RisingLetters text="Your work," />
          </span>
          <span className="login-hero__line login-hero__line--accent">
            <RisingLetters text="proven." step={45} />
          </span>
        </p>
        <p className="login-hero__lead">
          Drop in your CV, add GitHub and LinkedIn if you like, pick a design and get a portfolio
          site at your own address.
        </p>
        <ul className="login-hero__facts">
          <li>CV, GitHub, LinkedIn</li>
          <li>Live design previews</li>
          <li>Your own address</li>
        </ul>
      </div>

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
          {showDemoLogin && (
            <button
              className="login-provider"
              type="button"
              disabled={isSigningIn}
              onClick={() => void signInWithTestUser()}
            >
              {isSigningIn ? "Signing in..." : "Continue with demo account"}
            </button>
          )}
          {PROVIDERS.map(({ id, label, Icon }) => {
            const icon = <Icon className={`login-provider__icon login-provider__${id}`} />;
            if (providers[id]) {
              // A full-page navigation: Core runs the OAuth flow and redirects back with a
              // pf_session cookie (HTTP API Contracts §3, root /auth path, not /api).
              return (
                <a
                  key={id}
                  className="login-provider"
                  href={`${config.apiOrigin}/auth/${id}/start`}
                >
                  {icon}
                  Continue with {label}
                </a>
              );
            }
            return (
              <button
                key={id}
                className="login-provider login-provider--unavailable"
                type="button"
                disabled
                title="Not configured in this environment"
              >
                {icon}
                <span>
                  Continue with {label}
                  <span className="login-provider__note">Not configured in this environment</span>
                </span>
              </button>
            );
          })}
        </div>
        <p className="login-card__hint">
          Your Proofolio journey starts here. Your data stays yours.
        </p>
      </div>
    </section>
  );
}
