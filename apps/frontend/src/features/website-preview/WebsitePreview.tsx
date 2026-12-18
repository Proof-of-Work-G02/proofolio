import type { WebsiteStatus } from "@proofolio/contract-types";
import { useState } from "react";
import { Link } from "react-router";
import { api, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { useWebsitePreview } from "./useWebsitePreview.ts";
import "./WebsitePreview.css";

export interface WebsitePreviewProps {
  websiteId: string;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "getWebsitePreview"> &
    Partial<Pick<ApiClient, "updateWebsiteSection">>;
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

/**
 * The preview page body (FE-30): the draft rendered by the shared renderer inside a locked-down
 * iframe, with a Draft banner, a desktop/mobile width toggle, the renderer's warnings and a
 * Publish button. Everything except the iframe is app chrome; the iframe's body is exactly what
 * the render worker publishes (Template System Spec §6).
 */
export function WebsitePreview({ websiteId, client = api, onPublish }: WebsitePreviewProps) {
  const { state, reload } = useWebsitePreview(websiteId, client);
  const [viewport, setViewport] = useState<Viewport>("desktop");
  const [editingSectionId, setEditingSectionId] = useState<string | null>(null);
  const [draftData, setDraftData] = useState<Record<string, unknown> | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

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
  const sections = preview.content.sections.filter((section) =>
    ["HERO", "ABOUT", "EXPERIENCE", "EDUCATION", "SKILLS", "PROJECTS", "CONTACT"].includes(
      section.type,
    ),
  );
  const editingSection = sections.find((section) => section.id === editingSectionId);
  const isDirty =
    editingSection !== undefined &&
    draftData !== null &&
    JSON.stringify(draftData) !== JSON.stringify(editingSection.data);

  function beginEdit(sectionId: string) {
    const section = sections.find((candidate) => candidate.id === sectionId);
    if (!section) return;
    setEditingSectionId(sectionId);
    setDraftData(structuredClone(section.data) as unknown as Record<string, unknown>);
    setSaveError(null);
  }

  function discardEdit() {
    setEditingSectionId(null);
    setDraftData(null);
    setSaveError(null);
  }

  async function saveEdit() {
    if (!editingSection || !draftData || !client.updateWebsiteSection) return;
    setSaving(true);
    setSaveError(null);
    try {
      await client.updateWebsiteSection(
        websiteId,
        editingSection.id,
        { data: draftData as never },
      );
      discardEdit();
      reload();
    } catch {
      setSaveError("We couldn't save this section. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  function setDraftField(field: string, value: unknown) {
    setDraftData((current) => (current === null ? null : { ...current, [field]: value }));
  }

  const editingType = editingSection?.type;
  const draftJson = draftData === null ? "" : JSON.stringify(draftData, null, 2);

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
          <Button disabled={!canPublish} loading={publishing} onClick={onPublish}>
            {publishing ? "Publishing" : "Publish"}
          </Button>
        </div>
      </div>

      {sections.length > 0 && client.updateWebsiteSection && (
        <div className="website-preview__sections" aria-label="Editable website sections">
          {sections.map((section) => (
            <button
              key={section.id}
              type="button"
              className="website-preview__section-edit"
              aria-label={`Edit ${section.type.toLowerCase()} section`}
              onClick={() => beginEdit(section.id)}
            >
              <span aria-hidden="true">✎</span>
              {section.type}
            </button>
          ))}
        </div>
      )}

      {editingSection && draftData && (
        <section className="website-preview__editor" aria-labelledby="section-editor-title">
          <h2 id="section-editor-title">Edit {editingSection.type.toLowerCase()} section</h2>
          {editingType === "HERO" && (
            <>
              <label>
                Title
                <input
                  value={typeof draftData.title === "string" ? draftData.title : ""}
                  onChange={(event) => setDraftField("title", event.target.value)}
                />
              </label>
              <label>
                Subtitle
                <textarea
                  value={typeof draftData.subtitle === "string" ? draftData.subtitle : ""}
                  onChange={(event) => setDraftField("subtitle", event.target.value)}
                />
              </label>
            </>
          )}
          {editingType === "ABOUT" && (
            <label>
              Text
              <textarea
                value={typeof draftData.text === "string" ? draftData.text : ""}
                onChange={(event) => setDraftField("text", event.target.value)}
              />
            </label>
          )}
          {editingType === "SKILLS" && (
            <div>
              <span className="website-preview__editor-label">Skills</span>
              {(Array.isArray(draftData.items) ? draftData.items : []).map(
                (item, index) => (
                  <div className="website-preview__skill-row" key={index}>
                    <input
                      aria-label={`Skill ${index + 1}`}
                      value={typeof item === "string" ? item : ""}
                      onChange={(event) =>
                        setDraftField(
                          "items",
                          (draftData.items as unknown[]).map((current, currentIndex) =>
                            currentIndex === index ? event.target.value : current,
                          ),
                        )
                      }
                    />
                    <Button
                      variant="secondary"
                      type="button"
                      onClick={() =>
                        setDraftField(
                          "items",
                          (draftData.items as unknown[]).filter(
                            (_, currentIndex) => currentIndex !== index,
                          ),
                        )
                      }
                    >
                      Remove
                    </Button>
                  </div>
                ),
              )}
              <Button
                variant="secondary"
                type="button"
                onClick={() => setDraftField("items", [...(draftData.items as string[]), ""])}
              >
                Add skill
              </Button>
            </div>
          )}
          {editingType !== "HERO" &&
            editingType !== "ABOUT" &&
            editingType !== "SKILLS" && (
              <label>
                Section data (JSON)
                <textarea
                  value={draftJson}
                  onChange={(event) => {
                    try {
                      setDraftData(JSON.parse(event.target.value) as Record<string, unknown>);
                    } catch {
                      // Keep the last valid draft while the user is correcting JSON.
                    }
                  }}
                />
              </label>
            )}
          {saveError && <p role="alert">{saveError}</p>}
          <div className="website-preview__editor-actions">
            <Button type="button" disabled={!isDirty || saving} loading={saving} onClick={saveEdit}>
              Save
            </Button>
            <Button type="button" variant="secondary" disabled={saving} onClick={discardEdit}>
              Discard
            </Button>
          </div>
        </section>
      )}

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
