import { describe, expect, it, vi } from "vitest";
import { PAYLOAD_LIMIT_BYTES } from "../src/config";
import type { ErrorResponse } from "../src/errors";
import { render, type RenderResponse } from "../src/render";
import { assertMatches } from "./contract";
import { decode, fixtures, requestFor, sampleEvent, templates } from "./helpers";

const ok = (body: RenderResponse | ErrorResponse) => body as RenderResponse;
const failed = (body: RenderResponse | ErrorResponse) => body as ErrorResponse;

describe("render()", () => {
  it("returns the stylesheet and index.html last, matching the RenderResponse contract", () => {
    const outcome = render(sampleEvent, "req-1");
    expect(outcome.status).toBe(200);
    assertMatches("render-response", outcome.body);
    const { files, rendererVersion } = ok(outcome.body);
    expect(files.map((file) => file.path)).toEqual(["assets/style.css", "index.html"]);
    expect(files.map((file) => file.contentType)).toEqual([
      "text/css; charset=utf-8",
      "text/html; charset=utf-8",
    ]);
    expect(rendererVersion).toMatch(/^\d+\.\d+\.\d+$/);
    const html = decode(files, "index.html");
    expect(html).toContain('<link rel="stylesheet" href="assets/style.css" />');
    expect(html).not.toContain("<script");
  });

  it.each(templates)("renders every released template: $id $version", ({ id, version }) => {
    const outcome = render(requestFor(fixtures.full!, id, version), "req-2");
    expect(outcome.status).toBe(200);
  });

  it("uses the request's template, not the informational ids inside the draft", () => {
    const request = { ...sampleEvent, templateId: "minimal", templateVersion: "1.0.0" };
    const outcome = render(request, "req-3");
    expect(outcome.status).toBe(200);
    const css = decode(ok(outcome.body).files, "assets/style.css");
    const minimal = decode(
      ok(render(requestFor(fixtures.full!, "minimal", "1.0.0"), "r").body).files,
      "assets/style.css",
    );
    expect(css).toBe(minimal);
  });

  it("returns 404 NOT_FOUND for an unknown template or version", () => {
    for (const [templateId, templateVersion] of [
      ["missing", "1.0.0"],
      ["classic", "9.9.9"],
    ]) {
      const outcome = render({ ...sampleEvent, templateId, templateVersion }, "req-4");
      expect(outcome.status).toBe(404);
      assertMatches("error-response", outcome.body);
      expect(failed(outcome.body).error).toMatchObject({ code: "NOT_FOUND", requestId: "req-4" });
    }
  });

  it("returns 422 VALIDATION_ERROR with field details for an invalid draft", () => {
    const draft = structuredClone(fixtures.full!) as {
      content: { sections: { data: Record<string, unknown> }[] };
    };
    delete draft.content.sections[0]!.data.title;
    draft.content.sections[2]!.data.items = [];
    const outcome = render({ ...sampleEvent, draft }, "req-5");
    expect(outcome.status).toBe(422);
    assertMatches("error-response", outcome.body);
    expect(failed(outcome.body).error.details).toEqual([
      {
        field: "draft.content.sections[0].data.title",
        message: "must have required property 'title'",
      },
      {
        field: "draft.content.sections[2].data.items",
        message: "must NOT have fewer than 1 items",
      },
    ]);
  });

  it("rejects an unknown section type (the contract's draft schema has no such type)", () => {
    const draft = structuredClone(fixtures.minimal!) as { content: { sections: unknown[] } };
    draft.content.sections.push({ id: "awards", type: "AWARDS", data: { items: [] } });
    const outcome = render({ ...sampleEvent, draft }, "req-6");
    expect(outcome.status).toBe(422);
    expect(failed(outcome.body).error.details).toEqual([
      { field: "draft.content.sections[1].type", message: "must be a known section type" },
    ]);
  });

  it("reports missing and extra top-level fields", () => {
    const outcome = render({ templateId: "classic", templateVersion: "1.0.0", extra: true }, "r");
    expect(outcome.status).toBe(422);
    expect(failed(outcome.body).error.details).toEqual([
      { field: "draft", message: "must have required property 'draft'" },
      { field: "extra", message: "must NOT have additional properties" },
    ]);
    expect(render(null, "r").status).toBe(422);
  });

  it("logs the renderer's warnings (here: items over the template limits) without content", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const outcome = render(requestFor(fixtures["max-items"]!, "classic", "1.0.1"), "req-7");
    expect(outcome.status).toBe(200);
    const lines = spy.mock.calls.map(
      ([line]) => JSON.parse(String(line)) as Record<string, unknown>,
    );
    spy.mockRestore();
    const warnings = lines.filter((line) => line.event === "render.section_skipped");
    expect(warnings.map((line) => line.warningCode)).toContain("ITEMS_TRUNCATED");
    for (const line of warnings) {
      expect(line).toMatchObject({ level: "WARN", service: "render-worker", requestId: "req-7" });
    }
  });

  it("fails with 500 PUBLISH_ASSET_ERROR when the output is over 6 MB", () => {
    const draft = structuredClone(fixtures.minimal!) as {
      content: { sections: { id: string; type: string; data: unknown }[] };
    };
    draft.content.sections.push({
      id: "about",
      type: "ABOUT",
      data: { text: "x".repeat(Math.ceil(PAYLOAD_LIMIT_BYTES * 0.8)) },
    });
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const outcome = render(requestFor(draft, "classic", "1.0.1"), "req-8");
    spy.mockRestore();
    expect(outcome.status).toBe(500);
    assertMatches("error-response", outcome.body);
    expect(failed(outcome.body).error.code).toBe("PUBLISH_ASSET_ERROR");
  });
});
