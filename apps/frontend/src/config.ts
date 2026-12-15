/**
 * The only place that reads environment variables. Everything else imports `config`.
 *
 * VITE_USE_MOCKS=true (set by `npm run dev:mock` through .env.mock) answers every Core
 * Backend call from the MSW mocks in src/api/mocks instead of the network.
 *
 * VITE_API_BASE_URL is the Core Backend origin (for example http://localhost:8000).
 * The frontend talks only to the Core Backend, and only under /api
 * (HTTP API Contracts §2.1 and §3), so the /api prefix is added here, not in the env file.
 *
 * VITE_AUTH_GOOGLE_ENABLED / VITE_AUTH_GITHUB_ENABLED (FE-36) turn on the matching login
 * button. Set one to "true" only when that OAuth app is registered and its client id and
 * secret are in the Core Backend's environment; anything else (or unset) keeps it disabled.
 */

const DEV_DEFAULT_API_ORIGIN = "http://localhost:8000";

export function parseApiOrigin(raw: string | undefined, isDev: boolean): string {
  const value = raw?.trim() || (isDev ? DEV_DEFAULT_API_ORIGIN : "");
  if (!value) {
    throw new Error("VITE_API_BASE_URL is not set. Copy apps/frontend/.env.example to .env.local.");
  }
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`VITE_API_BASE_URL is not a valid URL: "${value}"`);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error(`VITE_API_BASE_URL must use http or https: "${value}"`);
  }
  if (url.pathname !== "/" || url.search || url.hash) {
    throw new Error(
      `VITE_API_BASE_URL must be an origin only, without a path such as /api: "${value}"`,
    );
  }
  return url.origin;
}

/** True only for the exact text "true" (case and surrounding spaces ignored). */
export function parseFlag(raw: string | undefined): boolean {
  return raw?.trim().toLowerCase() === "true";
}

/**
 * The demo login (Core's local-only `POST /auth/test-login`) is shown only in the Vite dev
 * server or a mock build, never in a production build.
 */
export function isDemoLoginAvailable(isDev: boolean, mocks: boolean): boolean {
  return isDev || mocks;
}

const apiOrigin = parseApiOrigin(import.meta.env.VITE_API_BASE_URL, import.meta.env.DEV);

/**
 * Exported on its own (not only inside `config`) so the bundler can see it is `false` in a
 * normal build and leave the mock worker out entirely.
 */
export const useMocks = import.meta.env.VITE_USE_MOCKS === "true";

export const config = {
  /** Core Backend origin, e.g. http://localhost:8000. */
  apiOrigin,
  /** Base URL for every API call, e.g. http://localhost:8000/api. */
  apiBaseUrl: `${apiOrigin}/api`,
  /** True in `npm run dev:mock`: API calls are answered by the MSW browser worker. */
  useMocks,
  /** Which OAuth login buttons are enabled in this build. */
  authProviders: {
    google: parseFlag(import.meta.env.VITE_AUTH_GOOGLE_ENABLED),
    github: parseFlag(import.meta.env.VITE_AUTH_GITHUB_ENABLED),
  },
  /** Show "Continue with demo account" (dev server and mock mode only). */
  showDemoLogin: isDemoLoginAvailable(import.meta.env.DEV, useMocks),
} as const;
