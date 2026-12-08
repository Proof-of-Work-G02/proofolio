import { config } from "../config.ts";
import { createApiClient } from "./client.ts";
import { createAuthMeCsrfSource } from "./csrf.ts";
import type { ApiError } from "./errors.ts";

let unauthenticatedHandler: ((error: ApiError) => void) | null = null;

/**
 * Sets what happens when an /api call answers 401. main.tsx sets it to a redirect to /login
 * once the router exists (createLoginRedirect); it lives here, not in the router module, to
 * keep api free of an import cycle through the pages.
 */
export function setOnUnauthenticated(handler: ((error: ApiError) => void) | null): void {
  unauthenticatedHandler = handler;
}

/** The app's Core Backend client. Import this; build your own only in tests. */
export const api = createApiClient({
  baseUrl: config.apiBaseUrl,
  // PROVISIONAL: see csrf.ts. /auth/me lives outside /api, so it is built from the origin.
  csrf: createAuthMeCsrfSource({ url: `${config.apiOrigin}/auth/me` }),
  onUnauthenticated: (error) => unauthenticatedHandler?.(error),
});

export type { ApiClient, ApiClientOptions, CreateJobInput, RequestOptions } from "./client.ts";
export { createApiClient } from "./client.ts";
export type { CsrfTokenSource } from "./csrf.ts";
export { createAuthMeCsrfSource } from "./csrf.ts";
export type { ErrorDetail } from "./errors.ts";
export { ApiError, NetworkError, isApiError } from "./errors.ts";
export { createLoginRedirect } from "./loginRedirect.ts";
