import { readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import type { RenderedFile } from "../src/render";

export const repositoryRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const fixturesDir = join(dirname(fileURLToPath(import.meta.url)), "fixtures");

export function readJson<T = unknown>(path: string): T {
  return JSON.parse(readFileSync(path, "utf8")) as T;
}

/** Fixture drafts: the contract example plus edge cases (Template System Spec §6). */
export const fixtures: Record<string, Record<string, unknown>> = {
  full: readJson(join(repositoryRoot, "contracts", "examples", "website-draft.json")),
  minimal: readJson(join(fixturesDir, "minimal.json")),
  "long-text": readJson(join(fixturesDir, "long-text.json")),
  "max-items": readJson(join(fixturesDir, "max-items.json")),
};

/** Every released template version, from the generated registry. */
export const templates = readJson<{ id: string; version: string }[]>(
  join(repositoryRoot, "packages", "templates", "registry.json"),
).map(({ id, version }) => ({ id, version }));

export function requestFor(draft: Record<string, unknown>, id: string, version: string) {
  return {
    draft: { ...draft, templateId: id, templateVersion: version },
    templateId: id,
    templateVersion: version,
  };
}

export function decode(files: RenderedFile[], path: string): string {
  const file = files.find((candidate) => candidate.path === path);
  if (!file) throw new Error(`No ${path} in the response`);
  return Buffer.from(file.contentBase64, "base64").toString("utf8");
}

export const sampleEvent = readJson<Record<string, unknown>>(
  join(repositoryRoot, "contracts", "examples", "render-request.json"),
);

export const vectors = readJson<{
  secret: string;
  cases: {
    name: string;
    secret?: string;
    request: { method: string; path: string; headers: Record<string, string>; body: string };
    canonicalString: string;
    verifyAt: number;
    expected: "valid" | "invalid" | "expired";
  }[];
}>(join(repositoryRoot, "contracts", "hmac", "test-vectors.json"));
