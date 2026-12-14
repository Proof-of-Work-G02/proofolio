import type { SiteTemplate, TemplateManifest } from "@proofolio/site-renderer";

/**
 * Every released template bundle (`packages/templates/<id>/<version>/`, Template System Spec §3).
 * Released versions are immutable and all of them stay in the build, so a draft keeps rendering
 * with the exact version it names (`WebsitePreview.templateVersion`), not the latest one. Each
 * bundle is its own lazy chunk: the preview loads only the one it needs.
 */
const manifests = import.meta.glob<TemplateManifest>(
  "../../../../../packages/templates/*/*/template.json",
  { import: "default" },
);
const stylesheets = import.meta.glob<string>("../../../../../packages/templates/*/*/theme.css", {
  query: "?raw",
  import: "default",
});

const bundlePath = (templateId: string, templateVersion: string, file: string) =>
  `../../../../../packages/templates/${templateId}/${templateVersion}/${file}`;

/**
 * Loads the template bundle a draft names. Resolves `undefined` when this build has no such
 * id and version. Lookups are exact keys of the bundled map, so an id or version from the API
 * can never reach any other file.
 */
export async function loadTemplate(
  templateId: string,
  templateVersion: string,
): Promise<SiteTemplate | undefined> {
  const loadManifest = manifests[bundlePath(templateId, templateVersion, "template.json")];
  const loadCss = stylesheets[bundlePath(templateId, templateVersion, "theme.css")];
  if (!loadManifest || !loadCss) return undefined;

  const [manifest, css] = await Promise.all([loadManifest(), loadCss()]);
  if (manifest.id !== templateId || manifest.version !== templateVersion) return undefined;
  return { manifest, css };
}
