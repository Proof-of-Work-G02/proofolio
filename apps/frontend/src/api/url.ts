import { config } from "../config.ts";

/**
 * Builds a Core Backend URL. `path` is relative to /api, for example apiUrl("/jobs/123").
 * The typed client and its mock server come in FE-22.
 */
export function apiUrl(path: `/${string}`): string {
  return `${config.apiBaseUrl}${path}`;
}
