import type { WebsiteStatus } from "@proofolio/contract-types";
import { useState } from "react";
import { Link } from "react-router";
import { api, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { SectionEditor } from "../section-editor/SectionEditor.tsx";
import { useWebsitePreview } from "./useWebsitePreview.ts";
import "./WebsitePreview.css";

export interface WebsitePreviewProps {
  websiteId: string;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "getWebsitePreview"> & Partial<Pick<ApiClient, "updateWebsiteSection">>;
  /**
   * Opens the publish dialog (FE-31). Until that exists the page passes nothing and the
   * Publish button stays disabled.
   */
  onPublish?: () => void;
}

export const VIEWPORTS = {
  desktop: { label: "Desktop", width: 1280 },
  mobile: { label: "Mobile", width: 390 },
} as const;

export type Viewport = keyof typeof VIEWPORTS;

/**
 * An empty `sandbox` grants nothing: no scripts, no same-origin access (so no cookies, storage
 * or reach into the app), no forms, no popups and no top-level navigation. The draft is
 * untrusted AI output (Shared Data Contracts §9.6).
 */
export const PREVIEW_SANDBOX = "";

/** Website statuses from which POST /api/websites/{websiteId}/publish may be sent. */
const PUBLISHABLE: ReadonlySet<WebsiteStatus> = new Set([
  "PREVIEW_READY",
  "PUBLISH_FAILED",
  "PUBLISHED",
]);

/** Statuses in which PUT /api/websites/{websiteId}/sections/{sectionId} is accepted. */
const EDITABLE: ReadonlySet<WebsiteStatus> = new Set(["PREVIEW_READY", "PUBLISH_FAILED"]);

/**
 * The preview page body (FE-30): the draft rendered by the shared renderer inside a locked-down
 * iframe, with a Draft banner, a desktop/mobile width toggle, the renderer's warnings and a
 * Publish button. Everything except the iframe is app chrome; the iframe's body is exactly what
 * the render worker publishes (Template System Spec §6).
 */
export function WebsitePreview({ websiteId, client = api, onPublish }: WebsitePreviewProps) {
  const { state, reload, replace } = useWebsitePreview(websiteId, client);
  const [viewport, setViewport] = useState<Viewport>("desktop");
  const [editing, setEditing] = useState(false);

  switch (state.kind) {
    case "loading":
      return (
        <section className="website-preview">
          <p role="status">Loading your preview…</p>
        </section>
      );
    case "not-found":
      return (
        <section className="website-preview">
          <ErrorBanner message="We couldn't find this website. Check the link, or start a new website." />
          <div className="website-preview__actions">
            <Link className="button button--secondary" to="/new">
              Start a new website
            </Link>
          </div>
        </section>
      );
    case "denied":
      return (
        <section className="website-preview">
          <ErrorBanner
            message="You don't have access to this website."
            {...(state.requestId ? { requestId: state.requestId } : {})}
          />
        </section>
      );
    case "not-ready":
      return (
        <section className="website-preview">
          <ErrorBanner message="Your website isn't ready to preview yet. It is still being generated." />
          <div className="website-preview__actions">
            <Button variant="secondary" onClick={reload}>
              Check again
            </Button>
          </div>
        </section>
      );
    case "unknown-template":
      return (
        <section className="website-preview">
          <ErrorBanner
            message={`This website uses template ${state.templateId} ${state.templateVersion}, which this version of the app can't show. Reload the page to get the latest app.`}
          />
        </section>
      );
    case "error":
      return (
        <section className="website-preview">
          <ErrorBanner
            message="We couldn't load your preview. Please try again."
            {...(state.requestId ? { requestId: state.requestId } : {})}
          />
          <div className="website-preview__actions">
            <Button variant="secondary" onClick={reload}>
              Try again
            </Button>
          </div>
        </section>
      );
  }

  const { preview, rendered } = state;
  const { width } = VIEWPORTS[viewport];
  const publishing = preview.status === "PUBLISHING";
  const canPublish = onPublish !== undefined && PUBLISHABLE.has(preview.status);
  const updateSection = EDITABLE.has(preview.status)
    ? client.updateWebsiteSection?.bind(client)
    : undefined;
  const canEdit = updateSection !== undefined;

  return (
    <section className="website-preview">
      <div className="website-preview__toolbar">
        <p className="website-preview__banner" role="note">
          <strong>Draft</strong>
          <span>Only you can see this preview. It goes live when you publish it.</span>
        </p>
        <div className="website-preview__controls">
          <div className="website-preview__viewports" role="group" aria-label="Preview width">
            {(Object.keys(VIEWPORTS) as Viewport[]).map((key) => (
              <button
                key={key}
                type="button"
                className="website-preview__viewport"
                aria-pressed={viewport === key}
                onClick={() => setViewport(key)}
              >
                {VIEWPORTS[key].label}
              </button>
            ))}
          </div>
          {canEdit && (
            <Button variant="secondary" onClick={() => setEditing(true)}>
              Edit content
            </Button>
          )}
          <Button disabled={!canPublish} loading={publishing} onClick={onPublish}>
            {publishing ? "Publishing" : "Publish"}
          </Button>
        </div>
      </div>

      {/* Focusable so keyboard users can scroll the desktop width sideways (axe
          scrollable-region-focusable). */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="website-preview__stage" role="region" aria-label="Preview frame" tabIndex={0}>
        <iframe
          className="website-preview__frame"
          title="Website preview"
          sandbox={PREVIEW_SANDBOX}
          referrerPolicy="no-referrer"
          srcDoc={rendered.srcDoc}
          width={width}
          style={{ width: `${width}px` }}
          data-viewport={viewport}
        />
      </div>

      {editing && updateSection !== undefined && (
        <SectionEditor
          preview={preview}
          client={{
            updateWebsiteSection: updateSection,
            getWebsitePreview: (id, options) => client.getWebsitePreview(id, options),
          }}
          onSaved={(updated) => void replace(updated)}
          onClose={() => setEditing(false)}
        />
      )}

      {rendered.warnings.length > 0 && (
        <section className="website-preview__warnings" aria-labelledby="preview-warnings-title">
          <h2 id="preview-warnings-title" className="website-preview__warnings-title">
            Notes about this preview
          </h2>
          <ul>
            {rendered.warnings.map((warning, index) => (
              <li key={`${warning.code}-${warning.sectionId ?? ""}-${index}`}>{warning.message}</li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
