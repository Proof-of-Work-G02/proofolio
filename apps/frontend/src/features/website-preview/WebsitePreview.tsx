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
    Partial<Pick<ApiClient, "updateWebsiteSection" | "deleteWebsiteSection">>;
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
  const [editMode, setEditMode] = useState(false);
  const [draftSections, setDraftSections] = useState<Record<string, unknown>[] | null>(null);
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
  const fixedSections = preview.content.sections.filter((section) =>
    ["HERO", "ABOUT", "EXPERIENCE", "EDUCATION", "SKILLS", "PROJECTS", "CONTACT"].includes(
      section.type,
    ),
  );
  const repeatableTypes = ["EXPERIENCE", "EDUCATION", "SKILLS", "PROJECTS"] as const;
  const editBaseline = [
    ...fixedSections,
    ...repeatableTypes
      .filter((type) => !fixedSections.some((section) => section.type === type))
      .map((type) => ({
        id: type.toLowerCase(),
        type,
        data: { items: [] },
      })),
  ];
  const isDirty =
    draftSections !== null && JSON.stringify(draftSections) !== JSON.stringify(editBaseline);

  function beginEdit() {
    const initial = structuredClone(editBaseline) as unknown as Record<string, unknown>[];
    setDraftSections(initial);
    setEditMode(true);
    setSaveError(null);
  }

  function discardEdit() {
    setEditMode(false);
    setDraftSections(null);
    setSaveError(null);
  }

  async function saveEdit() {
    if (!draftSections || !client.updateWebsiteSection) return;
    setSaving(true);
    setSaveError(null);
    try {
      for (const section of draftSections) {
        const data = (section.data ?? {}) as Record<string, unknown>;
        const original = fixedSections.find((candidate) => candidate.id === section.id);
        const isRepeatable = repeatableTypes.includes(
          section.type as (typeof repeatableTypes)[number],
        );
        const isEmpty = isRepeatable && Array.isArray(data.items) && data.items.length === 0;
        if (isEmpty) {
          if (original && client.deleteWebsiteSection) {
            await client.deleteWebsiteSection(websiteId, String(section.id));
          }
          continue;
        }
        if (!original || JSON.stringify(original) !== JSON.stringify(section)) {
          await client.updateWebsiteSection(websiteId, String(section.id), {
            data: section.data as never,
          });
        }
      }
      discardEdit();
      reload();
    } catch {
      setSaveError("We couldn't save the website. Please try again.");
    } finally {
      setSaving(false);
    }
  }

  function setSectionData(sectionId: string, data: Record<string, unknown>) {
    setDraftSections(
      (current) =>
        current?.map((section) => (section.id === sectionId ? { ...section, data } : section)) ??
        null,
    );
  }

  function updateSectionData(section: Record<string, unknown>, field: string, value: unknown) {
    const data = (section.data ?? {}) as Record<string, unknown>;
    setSectionData(String(section.id), { ...data, [field]: value });
  }

  function updateItem(
    section: Record<string, unknown>,
    collection: string,
    index: number,
    field: string,
    value: unknown,
  ) {
    const data = (section.data ?? {}) as Record<string, unknown>;
    const items = Array.isArray(data[collection]) ? [...data[collection]] : [];
    items[index] = { ...(items[index] as Record<string, unknown>), [field]: value };
    setSectionData(String(section.id), { ...data, [collection]: items });
  }

  function fieldLabel(field: string) {
    return field
      .replace(/([a-z])([A-Z])/g, "$1 $2")
      .replace(/^./, (letter) => letter.toUpperCase());
  }

  return (
    <section className="website-preview">
      <div className="website-preview__toolbar">
        <p className="website-preview__banner" role="note">
          <strong>Draft</strong>
          <span>Only you can see this preview. It goes live when you publish it.</span>
        </p>
        {editMode ? (
          <div className="website-preview__controls">
            <Button variant="secondary" onClick={discardEdit}>
              Back to preview
            </Button>
            <Button disabled={!isDirty || saving} loading={saving} onClick={saveEdit}>
              Save changes
            </Button>
          </div>
        ) : (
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
            {client.updateWebsiteSection && (
              <Button variant="secondary" onClick={beginEdit}>
                Edit site
              </Button>
            )}
            <Button disabled={!canPublish} loading={publishing} onClick={onPublish}>
              {publishing ? "Publishing" : "Publish"}
            </Button>
          </div>
        )}
      </div>

      {editMode && draftSections ? (
        <section className="website-preview__site-editor" aria-labelledby="site-editor-title">
          <div className="website-preview__site-editor-header">
            <p>Editing website</p>
            <h2 id="site-editor-title">Edit your site</h2>
          </div>
          <div className="website-preview__site-editor-sections">
            {draftSections.map((section) => {
              const data = (section.data ?? {}) as Record<string, unknown>;
              const type = String(section.type);
              const items = Array.isArray(data.items)
                ? (data.items as Record<string, unknown>[])
                : [];
              return (
                <section className="website-preview__site-section" key={String(section.id)}>
                  <div className="website-preview__site-section-heading">
                    <div>
                      <span className="website-preview__site-section-kicker">Section</span>
                      <h3>{fieldLabel(type)}</h3>
                    </div>
                  </div>

                  {type === "HERO" && (
                    <>
                      <label className="website-preview__site-field">
                        <span>Title</span>
                        <input
                          value={String(data.title ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "title", event.target.value)
                          }
                        />
                      </label>
                      <label className="website-preview__site-field">
                        <span>Subtitle</span>
                        <textarea
                          value={String(data.subtitle ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "subtitle", event.target.value)
                          }
                        />
                      </label>
                    </>
                  )}

                  {type === "ABOUT" && (
                    <>
                      <label className="website-preview__site-field">
                        <span>Text</span>
                        <textarea
                          value={String(data.text ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "text", event.target.value)
                          }
                        />
                      </label>
                      <label className="website-preview__site-field">
                        <span>Location</span>
                        <input
                          value={String(data.location ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "location", event.target.value)
                          }
                        />
                      </label>
                    </>
                  )}

                  {type === "SKILLS" && (
                    <div className="website-preview__repeatable">
                      <span className="website-preview__repeatable-title">Skills</span>
                      {(Array.isArray(data.items) ? (data.items as unknown[]) : []).map(
                        (item, index) => (
                          <div className="website-preview__repeatable-row" key={index}>
                            <input
                              aria-label={`Skill ${index + 1}`}
                              value={String(item ?? "")}
                              onChange={(event) => {
                                const next = [...(data.items as unknown[])];
                                next[index] = event.target.value;
                                setSectionData(String(section.id), { ...data, items: next });
                              }}
                            />
                            <Button
                              variant="secondary"
                              type="button"
                              onClick={() =>
                                setSectionData(String(section.id), {
                                  ...data,
                                  items: (data.items as unknown[]).filter(
                                    (_, itemIndex) => itemIndex !== index,
                                  ),
                                })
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
                        onClick={() =>
                          setSectionData(String(section.id), {
                            ...data,
                            items: [...(Array.isArray(data.items) ? data.items : []), ""],
                          })
                        }
                      >
                        Add skill
                      </Button>
                    </div>
                  )}

                  {(type === "EXPERIENCE" || type === "EDUCATION" || type === "PROJECTS") && (
                    <div className="website-preview__repeatable">
                      {items.map((item, index) => (
                        <div className="website-preview__item-editor" key={index}>
                          {(type === "EXPERIENCE"
                            ? [
                                "company",
                                "position",
                                "description",
                                "startDate",
                                "endDate",
                                "isCurrent",
                              ]
                            : type === "EDUCATION"
                              ? ["institution", "degree", "fieldOfStudy", "startDate", "endDate"]
                              : ["name", "description", "url", "technologies"]
                          ).map((field) => {
                            const value = item[field];
                            if (field === "isCurrent") {
                              return (
                                <label className="website-preview__check-field" key={field}>
                                  <input
                                    type="checkbox"
                                    checked={Boolean(value)}
                                    onChange={(event) =>
                                      updateItem(
                                        section,
                                        "items",
                                        index,
                                        field,
                                        event.target.checked,
                                      )
                                    }
                                  />
                                  <span>{fieldLabel(field)}</span>
                                </label>
                              );
                            }
                            if (field === "technologies") {
                              return (
                                <label className="website-preview__site-field" key={field}>
                                  <span>{fieldLabel(field)}</span>
                                  <input
                                    value={Array.isArray(value) ? value.map(String).join(", ") : ""}
                                    onChange={(event) =>
                                      updateItem(
                                        section,
                                        "items",
                                        index,
                                        field,
                                        event.target.value
                                          .split(",")
                                          .map((entry) => entry.trim())
                                          .filter(Boolean),
                                      )
                                    }
                                  />
                                </label>
                              );
                            }
                            return (
                              <label className="website-preview__site-field" key={field}>
                                <span>{fieldLabel(field)}</span>
                                {field === "description" ? (
                                  <textarea
                                    value={String(value ?? "")}
                                    onChange={(event) =>
                                      updateItem(section, "items", index, field, event.target.value)
                                    }
                                  />
                                ) : (
                                  <input
                                    value={String(value ?? "")}
                                    onChange={(event) =>
                                      updateItem(section, "items", index, field, event.target.value)
                                    }
                                  />
                                )}
                              </label>
                            );
                          })}
                          <Button
                            variant="secondary"
                            type="button"
                            onClick={() =>
                              setSectionData(String(section.id), {
                                ...data,
                                items: items.filter((_, itemIndex) => itemIndex !== index),
                              })
                            }
                          >
                            Remove item
                          </Button>
                        </div>
                      ))}
                      <Button
                        variant="secondary"
                        type="button"
                        onClick={() => {
                          const defaults: Record<string, Record<string, unknown>> = {
                            EXPERIENCE: {
                              company: "",
                              position: "",
                              description: "",
                              startDate: "",
                              endDate: "",
                              isCurrent: false,
                            },
                            EDUCATION: {
                              institution: "",
                              degree: "",
                              fieldOfStudy: "",
                              startDate: "",
                              endDate: "",
                            },
                            PROJECTS: { name: "", description: "", url: "", technologies: [] },
                          };
                          setSectionData(String(section.id), {
                            ...data,
                            items: [...items, defaults[type] ?? {}],
                          });
                        }}
                      >
                        Add item
                      </Button>
                    </div>
                  )}

                  {type === "CONTACT" && (
                    <>
                      <label className="website-preview__site-field">
                        <span>Email</span>
                        <input
                          value={String(data.email ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "email", event.target.value)
                          }
                        />
                      </label>
                      <label className="website-preview__site-field">
                        <span>Phone</span>
                        <input
                          value={String(data.phone ?? "")}
                          onChange={(event) =>
                            updateSectionData(section, "phone", event.target.value)
                          }
                        />
                      </label>
                    </>
                  )}
                </section>
              );
            })}
          </div>
          {saveError && <p role="alert">{saveError}</p>}
        </section>
      ) : (
        <>
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
          <div
            className="website-preview__stage"
            role="region"
            aria-label="Preview frame"
            tabIndex={0}
          >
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
        </>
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
