import type { WebsiteDraft } from "@proofolio/contract-types";
import { useEffect, useState } from "react";
import sampleDraft from "../../../../../contracts/examples/website-draft.json";
import { latestTemplateVersion, loadTemplate } from "../website-preview/templates.ts";

/**
 * The template's own colours, read from its theme.css (`--pf-bg`, `--pf-ink`, `--pf-accent`), so
 * the showcase around the preview takes on the look of the template being shown.
 */
export interface TemplatePalette {
  background: string;
  ink: string;
  accent: string;
}

export type TemplateSample =
  | { kind: "loading" }
  | { kind: "ready"; srcDoc: string; palette: TemplatePalette | null }
  /** This build has no bundle for the id and version the API listed. */
  | { kind: "unavailable" };

const cache = new Map<string, Promise<TemplateSample>>();

/** A hex colour only: anything else from the stylesheet is ignored rather than put in a style. */
function readColour(css: string, name: string): string | null {
  const match = new RegExp(`${name}\\s*:\\s*(#[0-9a-fA-F]{3,8})\\s*;`).exec(css);
  return match?.[1] ?? null;
}

function paletteOf(css: string): TemplatePalette | null {
  const background = readColour(css, "--pf-bg");
  const ink = readColour(css, "--pf-ink");
  const accent = readColour(css, "--pf-accent");
  return background && ink && accent ? { background, ink, accent } : null;
}

async function renderSample(templateId: string, templateVersion: string): Promise<TemplateSample> {
  const [template, { renderPreview }] = await Promise.all([
    loadTemplate(templateId, templateVersion),
    import("../website-preview/renderPreview.ts"),
  ]);
  if (!template) return { kind: "unavailable" };
  // The contract example draft stands in for the user's content, which does not exist yet: the
  // profile is built only after the job is sent (Template System Spec §7).
  const preview = {
    ...(sampleDraft as WebsiteDraft),
    templateId,
    templateVersion,
  };
  const { srcDoc } = renderPreview(preview as Parameters<typeof renderPreview>[0], template);
  return { kind: "ready", srcDoc, palette: paletteOf(template.css) };
}

/** Renders the sample portfolio with one template version, once per version for the session. */
export function useTemplateSample(templateId: string | null, templateVersion: string | null) {
  const [state, setState] = useState<{ key: string; sample: TemplateSample } | null>(null);
  const key = templateId && templateVersion ? `${templateId}@${templateVersion}` : null;

  useEffect(() => {
    if (!key || !templateId || !templateVersion) return;
    let cancelled = false;
    let pending = cache.get(key);
    if (!pending) {
      pending = renderSample(templateId, templateVersion).catch((): TemplateSample => ({
        kind: "unavailable",
      }));
      cache.set(key, pending);
    }
    void pending.then((sample) => {
      if (!cancelled) setState({ key, sample });
    });
    return () => {
      cancelled = true;
    };
  }, [key, templateId, templateVersion]);

  if (!key) return { kind: "unavailable" } as const;
  return state?.key === key ? state.sample : ({ kind: "loading" } as const);
}

const palettes = new Map<string, Promise<TemplatePalette | null>>();

/**
 * The colours of a template (its newest version in this build), for things that only need its
 * look, such as the covers on My sites. Null while loading or when the template is unknown.
 */
export function useTemplatePalette(templateId: string): TemplatePalette | null {
  const [state, setState] = useState<{ id: string; palette: TemplatePalette | null } | null>(null);

  useEffect(() => {
    let cancelled = false;
    let pending = palettes.get(templateId);
    if (!pending) {
      const version = latestTemplateVersion(templateId);
      pending = version
        ? loadTemplate(templateId, version).then(
            (template) => (template ? paletteOf(template.css) : null),
            () => null,
          )
        : Promise.resolve(null);
      palettes.set(templateId, pending);
    }
    void pending.then((palette) => {
      if (!cancelled) setState({ id: templateId, palette });
    });
    return () => {
      cancelled = true;
    };
  }, [templateId]);

  return state?.id === templateId ? state.palette : null;
}
