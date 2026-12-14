import react from "@vitejs/plugin-react";
import { rm } from "node:fs/promises";
import path from "node:path";
import type { Plugin } from "vite";
import { configDefaults, defineConfig } from "vitest/config";

/**
 * public/mockServiceWorker.js (from `npx msw init public/`) is only for `npm run dev:mock`.
 * Vite copies all of public/ into a build, so remove the worker from every build that is not
 * in mock mode.
 */
function dropMockWorkerFromBuild(): Plugin {
  let outDir = "";
  let isMockMode = false;
  return {
    name: "proofolio:drop-mock-worker",
    apply: "build",
    configResolved(resolved) {
      outDir = path.resolve(resolved.root, resolved.build.outDir);
      isMockMode = resolved.env.VITE_USE_MOCKS === "true";
    },
    async closeBundle() {
      if (!isMockMode) await rm(path.join(outDir, "mockServiceWorker.js"), { force: true });
    },
  };
}

export default defineConfig({
  plugins: [react(), dropMockWorkerFromBuild()],
  // @proofolio/site-renderer is linked from packages/; use the app's single React copy.
  resolve: { dedupe: ["react", "react-dom"] },
  server: {
    // Matches FRONTEND_URL in the root .env.example, which the Core Backend allows for CORS.
    port: 5173,
    strictPort: true,
  },
  test: {
    environment: "jsdom",
    globals: true,
    exclude: [...configDefaults.exclude, "e2e/**"],
    setupFiles: ["./src/test/setup.ts"],
    // App CSS is skipped in tests, but the preview inlines template theme.css (?raw) into its
    // frame, and tests compare it per template version.
    css: { include: [/packages\/templates\/.+\/theme\.css/] },
    // Pin the API origin so tests do not depend on a developer's .env.local.
    env: { VITE_API_BASE_URL: "http://localhost:8000" },
  },
});
