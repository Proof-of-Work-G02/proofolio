import type { WebsitePreview } from "@proofolio/contract-types";
import { useCallback, useEffect, useState } from "react";
import { isApiError, type ApiClient } from "../../api/index.ts";
import type { RenderedPreview } from "./renderPreview.ts";
import { loadTemplate } from "./templates.ts";

export type PreviewState =
  | { kind: "loading" }
  | { kind: "ready"; preview: WebsitePreview; rendered: RenderedPreview }
  /** 404 NOT_FOUND. */
  | { kind: "not-found" }
  /** 403: someone else's website. */
  | { kind: "denied"; requestId: string | null }
  /** 409 NOT_READY: no draft yet. */
  | { kind: "not-ready" }
  /** The draft names a template id or version this build does not have. */
  | { kind: "unknown-template"; templateId: string; templateVersion: string }
  | { kind: "error"; requestId: string | null };

/**
 * Loads GET /api/websites/{websiteId}/preview (HTTP API Contracts §3.3), then the template
 * version the draft names, then renders it with the shared renderer. The renderer (and its
 * react-dom/server) is a lazy chunk, loaded only on this page.
 */
export function useWebsitePreview(
  websiteId: string,
  client: Pick<ApiClient, "getWebsitePreview">,
): {
  state: PreviewState;
  reload: () => void;
  /** Shows a draft the server just returned (after a section was edited) without a reload. */
  replace: (preview: WebsitePreview) => Promise<void>;
} {
  const [state, setState] = useState<PreviewState>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function load(): Promise<PreviewState> {
      const preview = await client.getWebsitePreview(websiteId, { signal });
      const { templateId, templateVersion } = preview;
      const [template, { renderPreview }] = await Promise.all([
        loadTemplate(templateId, templateVersion),
        import("./renderPreview.ts"),
      ]);
      if (!template) return { kind: "unknown-template", templateId, templateVersion };
      return { kind: "ready", preview, rendered: renderPreview(preview, template) };
    }

    load().then(
      (next) => {
        if (!signal.aborted) setState(next);
      },
      (error: unknown) => {
        if (signal.aborted) return;
        setState(toErrorState(error));
      },
    );
    return () => controller.abort();
  }, [websiteId, client, attempt]);

  const reload = useCallback(() => {
    setState({ kind: "loading" });
    setAttempt((value) => value + 1);
  }, []);

  const replace = useCallback(async (preview: WebsitePreview) => {
    const [template, { renderPreview }] = await Promise.all([
      loadTemplate(preview.templateId, preview.templateVersion),
      import("./renderPreview.ts"),
    ]);
    if (!template) return;
    setState({ kind: "ready", preview, rendered: renderPreview(preview, template) });
  }, []);

  return { state, reload, replace };
}

function toErrorState(error: unknown): PreviewState {
  if (isApiError(error)) {
    if (error.status === 404) return { kind: "not-found" };
    if (error.status === 403) return { kind: "denied", requestId: error.requestId };
    if (error.code === "NOT_READY") return { kind: "not-ready" };
    return { kind: "error", requestId: error.requestId };
  }
  return { kind: "error", requestId: null };
}
