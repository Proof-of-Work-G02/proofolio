import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { renderSite, type SiteTemplate } from "../src";
import {
  fullDraft,
  longTextDraft,
  maliciousDraft,
  maxItemsDraft,
  minimalDraft,
  overLimitDraft,
  unknownSectionDraft,
} from "./fixtures";

const templatesDirectory = resolve(import.meta.dirname, "../../templates");
const templateIds = ["classic", "minimal"] as const;

function versionsFor(id: (typeof templateIds)[number]) {
  return readdirSync(resolve(templatesDirectory, id), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort();
}

function readTemplate(id: (typeof templateIds)[number], version: string): SiteTemplate {
  const versionDirectory = resolve(templatesDirectory, id, version);
  return {
    manifest: JSON.parse(readFileSync(resolve(versionDirectory, "template.json"), "utf8")),
    css: readFileSync(resolve(versionDirectory, "theme.css"), "utf8"),
  };
}

const fixtures = {
  full: fullDraft,
  minimal: minimalDraft,
  longText: longTextDraft,
  maxItems: maxItemsDraft,
  overLimit: overLimitDraft,
  malicious: maliciousDraft,
  unknownSection: unknownSectionDraft,
};

describe.each(templateIds)("%s template", (id) => {
  it.each(versionsFor(id))("renders every fixture using version %s", async (version) => {
    const template = readTemplate(id, version);
    for (const [fixtureName, draft] of Object.entries(fixtures)) {
      const result = renderSite({ draft, template, mode: "publish" });

      expect(result.html).not.toMatch(/<script/i);
      expect(result.html).not.toMatch(/\son[a-z]+\s*=\s*["']/i);
      await expect(result.bodyHtml).toMatchSnapshot(`${id}-${version}-${fixtureName}`);
    }
  });
});

it("lists every released version in the generated registry", () => {
  const registryPath = resolve(templatesDirectory, "registry.json");
  const registry = JSON.parse(readFileSync(registryPath, "utf8")) as {
    id: string;
    version: string;
    thumbnail: string;
    sections: { required: string[]; optional: string[] };
  }[];

  expect(Array.isArray(registry)).toBe(true);
  for (const id of templateIds) {
    for (const version of versionsFor(id)) {
      expect(registry).toContainEqual(
        expect.objectContaining({
          id,
          version,
          thumbnail: "thumbnail.webp",
          sections: expect.objectContaining({
            required: expect.any(Array),
            optional: expect.any(Array),
          }),
        }),
      );
    }
  }
});
