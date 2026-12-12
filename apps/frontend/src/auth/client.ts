import type { CsrfTokenSource } from "../api/csrf.ts";
import { NetworkError, toApiError } from "../api/errors.ts";

export type AuthUser = Readonly<Record<string, unknown>>;

export interface AuthSession {
  user: AuthUser;
  csrfToken: string;
}

export interface AuthClient extends CsrfTokenSource {
  getMe(): Promise<AuthSession>;
  loginWithTestUser(): Promise<void>;
  logout(): Promise<void>;
}

export interface AuthClientOptions {
  origin: string;
  fetch?: typeof fetch;
}

function isAuthSession(body: unknown): body is AuthSession {
  if (typeof body !== "object" || body === null || !("user" in body) || !("csrfToken" in body)) {
    return false;
  }
  return (
    typeof body.user === "object" &&
    body.user !== null &&
    !Array.isArray(body.user) &&
    typeof body.csrfToken === "string" &&
    body.csrfToken !== ""
  );
}

export function createAuthClient(options: AuthClientOptions): AuthClient {
  const doFetch = options.fetch ?? ((input, init) => globalThis.fetch(input, init));
  let pending: Promise<AuthSession> | null = null;

  async function loadSession(): Promise<AuthSession> {
    let response: Response;
    try {
      response = await doFetch(`${options.origin}/auth/me`, {
        method: "GET",
        headers: { Accept: "application/json" },
        credentials: "include",
      });
    } catch (error) {
      throw new NetworkError(error);
    }

    if (!response.ok) throw await toApiError(response);

    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new Error("GET /auth/me did not return valid JSON.");
    }
    if (!isAuthSession(body)) {
      throw new Error("GET /auth/me must return a user object and a csrfToken.");
    }
    return body;
  }

  function getMe(): Promise<AuthSession> {
    if (pending === null) {
      const request = loadSession();
      pending = request;
      request.catch(() => {
        if (pending === request) pending = null;
      });
    }
    return pending;
  }

  async function loginWithTestUser(): Promise<void> {
    let response: Response;
    try {
      response = await doFetch(`${options.origin}/auth/test-login`, {
        method: "POST",
        headers: { Accept: "application/json" },
        credentials: "include",
      });
    } catch (error) {
      throw new NetworkError(error);
    }

    if (!response.ok) throw await toApiError(response);
    pending = null;
  }

  async function logout(): Promise<void> {
    const session = await getMe();
    const csrfToken = session.csrfToken;
    let response: Response;
    try {
      response = await doFetch(`${options.origin}/auth/logout`, {
        method: "POST",
        headers: {
          Accept: "application/json",
          "X-CSRF-Token": csrfToken,
        },
        credentials: "include",
      });
    } catch (error) {
      throw new NetworkError(error);
    }

    if (!response.ok) {
      const error = await toApiError(response);
      if (error.code === "CSRF_INVALID" || response.status === 401) pending = null;
      throw error;
    }
    pending = null;
  }

  return {
    getMe,
    loginWithTestUser,
    async getToken() {
      return (await getMe()).csrfToken;
    },
    invalidate() {
      pending = null;
    },
    logout,
  };
}
