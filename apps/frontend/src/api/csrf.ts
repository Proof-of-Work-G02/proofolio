import { NetworkError, toApiError } from "./errors.ts";

/**
 * Where POST requests get their X-CSRF-Token value from.
 *
 * Kept behind this interface on purpose: the only thing the contract says is "Value of
 * csrfToken from GET /auth/me" (contracts/openapi/core-api.yaml, CsrfToken). The /auth/*
 * endpoints belong to BE-10 and are not specified in docs/ or contracts/ yet, so the rest of
 * the client must not depend on how the token is obtained.
 */
export interface CsrfTokenSource {
  /** Returns the current token, fetching it if needed. */
  getToken(): Promise<string>;
  /** Forgets the cached token, for example after a 403 CSRF_INVALID. */
  invalidate(): void;
}

/**
 * PROVISIONAL until BE-10 specifies /auth/*. Reads `csrfToken` from GET /auth/me (the only
 * field the contract names) and caches it until `invalidate()`. /auth/me is outside /api.
 */
export function createAuthMeCsrfSource(options: {
  /** Full URL of /auth/me, for example http://localhost:8000/auth/me. */
  url: string;
  fetch?: typeof fetch;
}): CsrfTokenSource {
  const doFetch = options.fetch ?? ((input, init) => globalThis.fetch(input, init));
  let pending: Promise<string> | null = null;

  async function load(): Promise<string> {
    let response: Response;
    try {
      response = await doFetch(options.url, {
        method: "GET",
        headers: { Accept: "application/json" },
        credentials: "include",
      });
    } catch (error) {
      throw new NetworkError(error);
    }
    if (!response.ok) throw await toApiError(response);
    const body: unknown = await response.json();
    if (
      typeof body === "object" &&
      body !== null &&
      "csrfToken" in body &&
      typeof body.csrfToken === "string" &&
      body.csrfToken !== ""
    ) {
      return body.csrfToken;
    }
    throw new Error("GET /auth/me did not return a csrfToken.");
  }

  return {
    getToken() {
      if (pending === null) {
        pending = load();
        // A failed load must not stick: the next call tries again.
        pending.catch(() => {
          pending = null;
        });
      }
      return pending;
    },
    invalidate() {
      pending = null;
    },
  };
}
