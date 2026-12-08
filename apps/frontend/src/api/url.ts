import { config } from "../config.ts";

/**
 * Builds a Core Backend URL. `path` is relative to /api, for example apiUrl("/jobs/123").
 * For Core Backend calls use the typed client (`api` from src/api/index.ts) instead.
 */
export function apiUrl(path: `/${string}`): string {
  return `${config.apiBaseUrl}${path}`;
}
