import {
  renderSite,
  type RenderWarning,
  type SiteTemplate,
  type WebsitePreview,
} from "@proofolio/site-renderer";

/**
 * Defence in depth for the preview document, on top of the iframe `sandbox` (which already
 * blocks scripts, forms and same-origin access) and the renderer's own escaping and URL
 * allowlist: nothing may load except the inline template CSS and https images.
 */
export const PREVIEW_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; img-src https: data:; base-uri 'none'; form-action 'none'";

export interface RenderedPreview {
  /** The full document for `<iframe srcdoc>`. */
  srcDoc: string;
  /** What goes inside `<body>`: byte-identical to what the render worker publishes. */
  bodyHtml: string;
  /** Renderer notes (skipped sections, dropped links), shown below the frame. */
  warnings: RenderWarning[];
}

/**
 * Renders a draft with the shared renderer in preview mode (Template System Spec §6). Only the
 * `<head>` is touched here, to add the CSP; the body is left exactly as `renderSite` returns it,
 * which is what the renderer-parity check compares with the published page.
 */
export function renderPreview(preview: WebsitePreview, template: SiteTemplate): RenderedPreview {
  const { html, bodyHtml, warnings } = renderSite({ draft: preview, template, mode: "preview" });
  const csp = `<meta http-equiv="Content-Security-Policy" content="${PREVIEW_CSP}" />`;
  const srcDoc = html.replace("<head>", `<head>${csp}`);
  return { srcDoc, bodyHtml, warnings };
}
