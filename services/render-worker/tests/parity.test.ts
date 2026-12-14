import { readFileSync } from "node:fs";
import { join } from "node:path";
import { renderSite, type RenderDraftInput, type TemplateManifest } from "@proofolio/site-renderer";
import { describe, expect, it } from "vitest";
import { handler } from "../src/lambda";
import { render, type RenderResponse } from "../src/render";
import { decode, fixtures, repositoryRoot, requestFor, templates } from "./helpers";

// renderer-parity (Template System Spec §6): what the preview shows is what gets published.
// The preview renders `renderSite({ mode: "preview" })` with the CSS inlined; the worker links
// assets/style.css instead. Everything inside <body> must be byte-identical, and the stylesheet
// must be the template's theme.css unchanged.
const bodyOf = (html: string) =>
  html.slice(html.indexOf("<body>") + 6, html.lastIndexOf("</body>"));

function previewFor(id: string, version: string, draft: RenderDraftInput) {
  const directory = join(repositoryRoot, "packages", "templates", id, version);
  const template = {
    manifest: JSON.parse(
      readFileSync(join(directory, "template.json"), "utf8"),
    ) as TemplateManifest,
    css: readFileSync(join(directory, "theme.css"), "utf8"),
  };
  return { ...renderSite({ draft, template, mode: "preview" }), theme: template.css };
}

const cases = templates.flatMap(({ id, version }) =>
  Object.keys(fixtures).map((fixture) => ({ id, version, fixture })),
);

describe("renderer parity: preview vs render worker", () => {
  it.each(cases)("$id $version / $fixture", async ({ id, version, fixture }) => {
    const request = requestFor(fixtures[fixture]!, id, version);
    const preview = previewFor(id, version, request.draft as RenderDraftInput);

    const http = render(request, "parity").body as RenderResponse;
    const lambda = (await handler(request, { awsRequestId: "parity" })) as RenderResponse;

    for (const { files } of [http, lambda]) {
      const published = decode(files, "index.html");
      expect(bodyOf(published)).toBe(preview.bodyHtml);
      expect(bodyOf(preview.html)).toBe(preview.bodyHtml);
      expect(decode(files, "assets/style.css")).toBe(preview.theme);
    }
  });
});
