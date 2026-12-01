import { describe, expect, it } from "vitest";
import { renderSite, resolveSections, type SectionComponentProps, type SiteTemplate } from "../src";
import {
  classicTemplate,
  fullDraft,
  longTextDraft,
  maliciousDraft,
  maxItemsDraft,
  minimalDraft,
  overLimitDraft,
  unknownSectionDraft,
} from "./fixtures";

describe("renderSite (Node)", () => {
  it("matches golden-file snapshots for all required fixtures", async () => {
    const fullPublish = renderSite({
      draft: fullDraft,
      template: classicTemplate,
      mode: "publish",
    });
    const minimalPublish = renderSite({
      draft: minimalDraft,
      template: classicTemplate,
      mode: "publish",
    });
    const longTextPublish = renderSite({
      draft: longTextDraft,
      template: classicTemplate,
      mode: "publish",
    });
    const maxItemsPublish = renderSite({
      draft: maxItemsDraft,
      template: classicTemplate,
      mode: "publish",
    });
    const maliciousPublish = renderSite({
      draft: maliciousDraft,
      template: classicTemplate,
      mode: "publish",
    });
    const unknownSectionPreview = renderSite({
      draft: unknownSectionDraft,
      template: classicTemplate,
      mode: "preview",
    });

    await expect(fullPublish.html).toMatchFileSnapshot("./__snapshots__/full-publish.html");
    await expect(fullPublish.bodyHtml).toMatchFileSnapshot("./__snapshots__/full-body.html");
    await expect(minimalPublish.bodyHtml).toMatchFileSnapshot("./__snapshots__/minimal-body.html");
    await expect(longTextPublish.bodyHtml).toMatchFileSnapshot(
      "./__snapshots__/long-text-body.html",
    );
    await expect(maxItemsPublish.bodyHtml).toMatchFileSnapshot(
      "./__snapshots__/max-items-body.html",
    );
    await expect(maliciousPublish.bodyHtml).toMatchFileSnapshot(
      "./__snapshots__/malicious-body.html",
    );
    await expect(unknownSectionPreview.bodyHtml).toMatchFileSnapshot(
      "./__snapshots__/unknown-section-body.html",
    );
  });

  it("produces byte-identical bodyHtml between preview and publish modes", () => {
    for (const draft of [fullDraft, minimalDraft, longTextDraft, maxItemsDraft, maliciousDraft]) {
      const preview = renderSite({ draft, template: classicTemplate, mode: "preview" });
      const publish = renderSite({ draft, template: classicTemplate, mode: "publish" });
      expect(preview.bodyHtml).toBe(publish.bodyHtml);
      expect(publish.warnings).toEqual([]);
      expect(publish.html).not.toContain("<script");
      expect(preview.html).not.toContain("<script");
    }
  });

  it("renders malicious fixture without scripts, inline handlers, or unsafe URLs", () => {
    const result = renderSite({
      draft: maliciousDraft,
      template: classicTemplate,
      mode: "preview",
    });

    expect(result.html).not.toMatch(/<script/i);
    expect(result.html).not.toMatch(/\son[a-z]+\s*=\s*["']/i);
    expect(result.html).not.toMatch(/href="javascript:/i);
    expect(result.html).not.toMatch(/href="vbscript:/i);
    expect(result.html).not.toMatch(/href="data:/i);
    expect(result.html).not.toMatch(/href="http:\/\//i);
    expect(result.html).not.toMatch(/href="\/\//i);

    // Legitimate https and mailto links still survive.
    expect(result.bodyHtml).toContain('href="https://github.com/alex-popescu-dev"');
    expect(result.bodyHtml).toContain('href="https://example.com/safe"');
    expect(result.bodyHtml).toContain('href="mailto:alex@example.com"');
    expect(result.bodyHtml).toContain('href="mailto:hello@example.com"');

    // Escaped plain text is still visible rather than silently lost.
    expect(result.bodyHtml).toContain("&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;");
    expect(result.warnings.some((warning) => warning.code === "DROPPED_URL")).toBe(true);

    // Inline CSS cannot break out of <style> in preview mode.
    const cssBreakout = renderSite({
      draft: minimalDraft,
      template: {
        ...classicTemplate,
        css: 'body{color:#111;}</style><div id="breakout">',
      },
      mode: "preview",
    });
    expect(cssBreakout.html).toContain("<style>body{color:#111;}<\\/style>");
  });

  it("skips unknown sections and lists them as warnings in preview mode only", () => {
    const preview = renderSite({
      draft: unknownSectionDraft,
      template: classicTemplate,
      mode: "preview",
    });
    const publish = renderSite({
      draft: unknownSectionDraft,
      template: classicTemplate,
      mode: "publish",
    });

    expect(preview.bodyHtml).not.toContain("TESTIMONIALS");
    expect(preview.bodyHtml).not.toContain("Great engineer");
    expect(preview.warnings).toEqual([
      {
        code: "UNKNOWN_SECTION",
        sectionId: "testimonials",
        sectionType: "TESTIMONIALS",
        message: 'Skipped unknown section type "TESTIMONIALS".',
      },
    ]);
    expect(publish.warnings).toEqual([]);
  });

  it("enforces manifest section order and skips unsupported sections", () => {
    const preview = renderSite({
      draft: unknownSectionDraft,
      template: classicTemplate,
      mode: "preview",
    });

    const heroIndex = preview.bodyHtml.indexOf('data-section-type="HERO"');
    const aboutIndex = preview.bodyHtml.indexOf('data-section-type="ABOUT"');
    const contactIndex = preview.bodyHtml.indexOf('data-section-type="CONTACT"');

    expect(heroIndex).toBeGreaterThan(-1);
    expect(aboutIndex).toBeGreaterThan(heroIndex);
    expect(contactIndex).toBeGreaterThan(aboutIndex);

    const restrictedTemplate: SiteTemplate = {
      ...classicTemplate,
      manifest: {
        ...classicTemplate.manifest,
        sections: {
          required: ["HERO", "ABOUT"],
          optional: [],
        },
        order: ["HERO", "ABOUT"],
      },
    };

    const restricted = renderSite({
      draft: fullDraft,
      template: restrictedTemplate,
      mode: "preview",
    });

    expect(restricted.bodyHtml).toContain('data-section-type="HERO"');
    expect(restricted.bodyHtml).toContain('data-section-type="ABOUT"');
    expect(restricted.bodyHtml).not.toContain('data-section-type="EXPERIENCE"');
    expect(
      restricted.warnings.filter((warning) => warning.code === "UNSUPPORTED_SECTION").length,
    ).toBe(5);
  });

  it("truncates lists beyond manifest.limits.maxItems and warns in preview mode", () => {
    const { sections, warnings } = resolveSections(
      overLimitDraft,
      classicTemplate.manifest,
      "preview",
    );

    const experience = sections.find((section) => section.type === "EXPERIENCE");
    const projects = sections.find((section) => section.type === "PROJECTS");
    const skills = sections.find((section) => section.type === "SKILLS");

    expect(experience?.type === "EXPERIENCE" && experience.data.items).toHaveLength(8);
    expect(projects?.type === "PROJECTS" && projects.data.items).toHaveLength(6);
    expect(skills?.type === "SKILLS" && skills.data.items).toHaveLength(20);
    if (skills?.type === "SKILLS") {
      const groupedCount = skills.data.groups?.reduce((sum, g) => sum + g.items.length, 0) ?? 0;
      expect(groupedCount).toBe(20);
    }

    expect(warnings.filter((w) => w.code === "ITEMS_TRUNCATED")).toHaveLength(3);
  });

  it("supports template-specific section component overrides", () => {
    function CustomHero({ id, data }: SectionComponentProps<"HERO">) {
      return (
        <header id={id} className="custom-hero" data-section-type="HERO">
          <h1>{data.title}</h1>
        </header>
      );
    }

    const customTemplate: SiteTemplate = {
      ...classicTemplate,
      components: {
        HERO: CustomHero,
      },
    };

    const result = renderSite({ draft: minimalDraft, template: customTemplate, mode: "publish" });
    expect(result.bodyHtml).toContain('class="custom-hero"');
  });
});
