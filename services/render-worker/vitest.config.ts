import { defineConfig } from "vitest/config";
// @ts-expect-error -- plain ESM helper without type declarations
import { rendererVersion } from "./scripts/renderer-version.mjs";

export default defineConfig({
  define: { __RENDERER_VERSION__: JSON.stringify(rendererVersion()) },
  resolve: { preserveSymlinks: true },
  test: { environment: "node", testTimeout: 30_000 },
});
