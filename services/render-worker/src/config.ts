import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/**
 * Lambda's synchronous invoke limit, which the contract applies to both the request and the
 * response (contracts/openapi/render-worker-api.yaml): 6 MB.
 */
export const PAYLOAD_LIMIT_BYTES = 6 * 1024 * 1024;

/** Per-render budget (Failure Handling Design, retry table: 10 s per render call). */
export const RENDER_TIMEOUT_MS = 10_000;

/** HMAC replay window, in seconds (contracts/README.md, "Service-to-service signing"). */
export const SIGNATURE_MAX_AGE_SECONDS = 60;

export const SERVICE_NAME = "render-worker";

// Source (src/*.ts) and bundle (dist/*.mjs) sit at the same depth, so the repository layout
// resolves the same way in tests, locally and inside the image (which mirrors the repository).
const repositoryRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");

export function templatesDir(): string {
  return process.env.TEMPLATES_DIR ?? resolve(repositoryRoot, "packages", "templates");
}

export function contractSchemasDir(): string {
  return process.env.CONTRACT_SCHEMAS_DIR ?? resolve(repositoryRoot, "contracts", "schemas");
}

declare const __RENDERER_VERSION__: string;

/** Version of `@proofolio/site-renderer`, injected at build time from its package.json. */
export const RENDERER_VERSION: string = __RENDERER_VERSION__;
