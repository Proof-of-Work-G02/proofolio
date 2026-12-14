import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { SiteTemplate, TemplateManifest } from "@proofolio/site-renderer";
import { templatesDir } from "./config";

const cache = new Map<string, SiteTemplate>();

/**
 * Loads a released template bundle (`packages/templates/<id>/<version>/`). Bundles are immutable,
 * so they are cached for the life of the process. Returns `undefined` for an unknown id or version.
 * `templateId` and `templateVersion` are already checked against the contract patterns, so they
 * cannot walk out of the templates folder.
 */
export function loadTemplate(
  templateId: string,
  templateVersion: string,
): SiteTemplate | undefined {
  const key = `${templateId}@${templateVersion}`;
  const hit = cache.get(key);
  if (hit) return hit;

  const directory = join(templatesDir(), templateId, templateVersion);
  const manifestPath = join(directory, "template.json");
  const cssPath = join(directory, "theme.css");
  if (!existsSync(manifestPath) || !existsSync(cssPath)) return undefined;

  const manifest = JSON.parse(readFileSync(manifestPath, "utf8")) as TemplateManifest;
  if (manifest.id !== templateId || manifest.version !== templateVersion) return undefined;

  const template: SiteTemplate = { manifest, css: readFileSync(cssPath, "utf8") };
  cache.set(key, template);
  return template;
}
