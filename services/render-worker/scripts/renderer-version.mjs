import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

/** Version of the installed @proofolio/site-renderer (the one pinned in package-lock.json). */
export function rendererVersion() {
  const entry = createRequire(import.meta.url).resolve("@proofolio/site-renderer");
  const manifest = JSON.parse(readFileSync(join(dirname(entry), "..", "package.json"), "utf8"));
  return manifest.version;
}
