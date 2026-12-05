import { renderToStaticMarkup } from "react-dom/server";
import { escapeHtml, sanitizeInlineCss, sanitizeStylesheetHref } from "./sanitize";
import { SiteView } from "./Site";
import type { RenderSiteOptions, RenderSiteResult, ResolvedSection } from "./types";
import { resolveSections } from "./validate";

function extractPageTitle(sections: readonly ResolvedSection[]): string {
  for (const section of sections) {
    if (section.type === "HERO") {
      return section.data.title;
    }
  }
  return "Portfolio";
}

function extractMetaDescription(sections: readonly ResolvedSection[]): string | undefined {
  for (const section of sections) {
    if (section.type === "HERO" && section.data.subtitle) {
      return section.data.subtitle;
    }
    if (section.type === "ABOUT") {
      return section.data.text;
    }
  }
  return undefined;
}

/**
 * Converts a `WebsiteDraft` and `SiteTemplate` into static HTML and CSS.
 * `bodyHtml` is byte-identical between `preview` and `publish`; preview warnings are returned
 * separately in `warnings` so preview chrome stays outside the portfolio markup.
 */
export function renderSite({
  draft,
  template,
  mode,
  stylesheetHref = "assets/style.css",
  inlineCss,
}: RenderSiteOptions): RenderSiteResult {
  const { sections, warnings } = resolveSections(draft, template.manifest, mode);
  const bodyHtml = renderToStaticMarkup(<SiteView sections={sections} template={template} />);

  const title = escapeHtml(extractPageTitle(sections));
  const description = extractMetaDescription(sections);
  const descriptionTag = description
    ? `<meta name="description" content="${escapeHtml(description)}" />`
    : "";

  const shouldInlineCss = inlineCss ?? mode === "preview";
  const styleTag = shouldInlineCss
    ? `<style>${sanitizeInlineCss(template.css)}</style>`
    : `<link rel="stylesheet" href="${escapeHtml(sanitizeStylesheetHref(stylesheetHref))}" />`;

  const html =
    `<!DOCTYPE html><html lang="en"><head>` +
    `<meta charset="utf-8" />` +
    `<meta name="viewport" content="width=device-width, initial-scale=1" />` +
    `<title>${title}</title>` +
    descriptionTag +
    styleTag +
    `</head><body>${bodyHtml}</body></html>`;

  return {
    html,
    bodyHtml,
    css: template.css,
    warnings,
  };
}
