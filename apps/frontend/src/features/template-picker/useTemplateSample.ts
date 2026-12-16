import type { WebsiteDraft } from "@proofolio/contract-types";
import { useEffect, useState } from "react";
import sampleDraft from "../../../../../contracts/examples/website-draft.json";
import { loadTemplate } from "../website-preview/templates.ts";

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
