import { describe, expect, it } from "vitest";
import { render, type RenderResponse } from "../src/render";
import { decode, fixtures, requestFor, templates } from "./helpers";

// Golden files per template version and fixture. Regenerate with `npm run test:update` after an
// intended renderer or template change, and review the diff.
describe.each(templates)("golden files: $id $version", ({ id, version }) => {
  it("style.css", async () => {
    const { files } = render(requestFor(fixtures.full!, id, version), "golden")
      .body as RenderResponse;
    await expect(decode(files, "assets/style.css")).toMatchFileSnapshot(
      `__golden__/${id}/${version}/style.css`,
    );
  });

  it.each(Object.keys(fixtures))("%s/index.html", async (fixture) => {
    const outcome = render(requestFor(fixtures[fixture]!, id, version), "golden");
    expect(outcome.status).toBe(200);
    const html = decode((outcome.body as RenderResponse).files, "index.html");
    await expect(html).toMatchFileSnapshot(`__golden__/${id}/${version}/${fixture}/index.html`);
  });
});
