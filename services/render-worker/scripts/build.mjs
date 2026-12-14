import { build } from "esbuild";
import { rendererVersion } from "./renderer-version.mjs";

// Bundles both entry points with the renderer, React and Ajv, so the image needs no node_modules.
// preserveSymlinks: resolve React from this package, not from the linked renderer's own folder.
await build({
  entryPoints: { server: "src/server.ts", lambda: "src/lambda.ts" },
  outdir: "dist",
  outExtension: { ".js": ".mjs" },
  bundle: true,
  platform: "node",
  target: "node22",
  format: "esm",
  preserveSymlinks: true,
  legalComments: "none",
  define: {
    __RENDERER_VERSION__: JSON.stringify(rendererVersion()),
    "process.env.NODE_ENV": '"production"',
  },
  banner: {
    js: 'import { createRequire as __createRequire } from "node:module"; const require = __createRequire(import.meta.url);',
  },
  logLevel: "info",
});
