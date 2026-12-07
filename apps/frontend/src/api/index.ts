import { config } from "../config.ts";
import { createApiClient } from "./client.ts";
import { createAuthMeCsrfSource } from "./csrf.ts";

/** The app's Core Backend client. Import this; build your own only in tests. */
export const api = createApiClient({
  baseUrl: config.apiBaseUrl,
  // PROVISIONAL: see csrf.ts. /auth/me lives outside /api, so it is built from the origin.
  csrf: createAuthMeCsrfSource({ url: `${config.apiOrigin}/auth/me` }),
});

export type { ApiClient, ApiClientOptions, CreateJobInput, RequestOptions } from "./client.ts";
export { createApiClient } from "./client.ts";
export type { CsrfTokenSource } from "./csrf.ts";
export { createAuthMeCsrfSource } from "./csrf.ts";
export type { ErrorDetail } from "./errors.ts";
export { ApiError, NetworkError, isApiError } from "./errors.ts";
