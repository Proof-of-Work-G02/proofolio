import type { WebsitePreview } from "@proofolio/contract-types";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api, isApiError, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import {
  emptyItem,
  fromFormState,
  isEditable,
  SECTION_DEFS,
  toFormState,
  type FieldDef,
  type FormErrors,
  type FormState,
} from "./sectionForm.ts";
import "./SectionEditor.css";

type Section = WebsitePreview["content"]["sections"][number];

export interface SectionEditorProps {
  preview: WebsitePreview;
  /** Called with the updated draft after a section was saved. */
  onSaved: (preview: WebsitePreview) => void;
  onClose: () => void;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "updateWebsiteSection" | "getWebsitePreview">;
}

type Data = Record<string, unknown>;

function withoutKey<T>(map: Record<string, T>, key: string): Record<string, T> {
  return Object.fromEntries(Object.entries(map).filter(([k]) => k !== key));
}

function describeFailure(error: unknown): { message: string; fields: FormErrors } {
  if (isApiError(error)) {
    if (error.code === "EDIT_CONFLICT") {
      return {
        message:
          "This section was changed somewhere else, so your changes weren't saved. " +
          "Choose Discard changes to see the latest version.",
        fields: {},
      };
    }
    if (error.code === "VALIDATION_ERROR") {
      const fields: FormErrors = {};
      for (const detail of error.details) fields[detail.field] ??= detail.message;
      return { message: "Some of the content isn't valid. Check the marked fields.", fields };
    }
    if (error.code === "NOT_READY") {
      return {
        message: "This website can't be edited right now. Reload the page and try again.",
        fields: {},
      };
    }
    if (error.status === 404) {
      return { message: "This section no longer exists. Reload the page.", fields: {} };
    }
  }
  return { message: "We couldn't save your changes. Please try again.", fields: {} };
}

/**
 * Edits the generated content one section at a time (HTTP API Contracts §3.3a). Each section is
 * saved on its own; unsaved edits of other sections are kept while you switch between them.
 */
export function SectionEditor({ preview, onSaved, onClose, client = api }: SectionEditorProps) {
  const sections = preview.content.sections.filter((s: Section) => isEditable(s.type));
  const [selectedId, setSelectedId] = useState(sections[0]?.id ?? "");
  const [drafts, setDrafts] = useState<Record<string, FormState>>({});
  /** Each draft's section data as it was when editing began, sent to detect other changes. */
  const [bases, setBases] = useState<Record<string, Data>>({});
  const [errors, setErrors] = useState<FormErrors>({});
  const [banner, setBanner] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [savedId, setSavedId] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const focusNewItem = useRef(false);
  const titleId = useId();

  const section = sections.find((s: Section) => s.id === selectedId);
  const def = section ? SECTION_DEFS[section.type] : undefined;
  const original = (section?.data ?? {}) as Data;
  const state: FormState | null = section
    ? (drafts[section.id] ?? toFormState(section.type, original))
    : null;
  const dirty = (id: string) => drafts[id] !== undefined;

  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    return () => previous?.focus();
  }, []);

  // Before the browser paints: a new entry goes to the top of the form, ready for typing.
  useLayoutEffect(() => {
    if (!focusNewItem.current) return;
    focusNewItem.current = false;
    const items = dialogRef.current?.querySelectorAll(".section-editor__item");
    const added = items?.[items.length - 1];
    added?.scrollIntoView?.({ block: "start", behavior: "instant" });
    added?.querySelector<HTMLElement>("input, textarea")?.focus({ preventScroll: true });
  });

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      // Keep Tab inside the dialog.
      const dialog = dialogRef.current;
      if (!dialog) return;
      const focusable = [
        ...dialog.querySelectorAll<HTMLElement>("button, input, textarea, [href]"),
      ].filter((el) => !(el as HTMLButtonElement).disabled);
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) return;
      if (!dialog.contains(document.activeElement) || document.activeElement === dialog) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  function select(id: string) {
    setSelectedId(id);
    setErrors({});
    setBanner(null);
    setSavedId(null);
  }

  function update(next: FormState) {
    if (!section) return;
    setDrafts((current) => ({ ...current, [section.id]: next }));
    setBases((current) => ({ [section.id]: original, ...current }));
    setSavedId(null);
  }

  function discard() {
    if (!section) return;
    setDrafts((current) => withoutKey(current, section.id));
    setBases((current) => withoutKey(current, section.id));
    setErrors({});
    setBanner(null);
  }

  async function save() {
    if (!section || !state || saving) return;
    const result = fromFormState(section.type, state, original);
    if (result.errors) {
      setErrors(result.errors);
      setBanner("Some of the content isn't valid. Check the marked fields.");
      return;
    }
    setErrors({});
    setBanner(null);
    setSaving(true);
    try {
      const updated = await client.updateWebsiteSection(preview.websiteId, section.id, {
        data: result.data,
        baseData: bases[section.id] ?? original,
      });
      setDrafts((current) => withoutKey(current, section.id));
      setBases((current) => withoutKey(current, section.id));
      setSavedId(section.id);
      onSaved(updated);
    } catch (error) {
      const failure = describeFailure(error);
      setErrors(failure.fields);
      setBanner(failure.message);
      // Fetch the newer content now, so that discarding the draft shows it.
      if (isApiError(error) && error.code === "EDIT_CONFLICT") {
        await client.getWebsitePreview(preview.websiteId).then(onSaved, () => {});
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="section-editor__backdrop">
      <div
        ref={dialogRef}
        className="section-editor"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <header className="section-editor__header">
          <h2 id={titleId} className="section-editor__title">
            Edit your content
          </h2>
          <p className="section-editor__intro">
            Change what the AI wrote. Each section is saved on its own, and the preview updates
            right away.
          </p>
        </header>

        <div className="section-editor__body">
          <nav className="section-editor__tabs" aria-label="Sections">
            {sections.map((s: Section) => (
              <button
                key={s.id}
                type="button"
                className="section-editor__tab"
                aria-current={s.id === selectedId ? "true" : undefined}
                onClick={() => select(s.id)}
              >
                {SECTION_DEFS[s.type]?.label ?? s.type}
                {dirty(s.id) && <span className="section-editor__dot" title="Unsaved changes" />}
                {dirty(s.id) && <span className="visually-hidden"> (unsaved changes)</span>}
              </button>
            ))}
          </nav>

          {section && def && state ? (
            <form
              className="section-editor__form"
              noValidate
              onSubmit={(event) => {
                event.preventDefault();
                void save();
              }}
            >
              {banner && (
                <p className="section-editor__banner" role="alert">
                  {banner}
                </p>
              )}
              {def.fields.map((field) => (
                <Field
                  key={field.key}
                  idPrefix={`${section.id}-field`}
                  field={field}
                  value={state.fields[field.key] ?? ""}
                  error={errors[field.key]}
                  onChange={(value) =>
                    update({ ...state, fields: { ...state.fields, [field.key]: value } })
                  }
                />
              ))}
              {def.items && (
                <div className="section-editor__items">
                  {errors.items && (
                    <p className="form-field__error" role="alert">
                      {errors.items}
                    </p>
                  )}
                  {state.items.map((item, index) => (
                    <fieldset key={index} className="section-editor__item">
                      <legend>
                        {def.items?.noun[0]?.toUpperCase()}
                        {def.items?.noun.slice(1)} {index + 1}
                      </legend>
                      {def.items?.fields.map((field) => (
                        <Field
                          key={field.key}
                          idPrefix={`${section.id}-item-${index}`}
                          field={field}
                          value={item[field.key] ?? ""}
                          error={errors[`items.${index}.${field.key}`]}
                          onChange={(value) =>
                            update({
                              ...state,
                              items: state.items.map((it, i) =>
                                i === index ? { ...it, [field.key]: value } : it,
                              ),
                            })
                          }
                        />
                      ))}
                      <Button
                        variant="secondary"
                        className="section-editor__remove"
                        onClick={() =>
                          update({ ...state, items: state.items.filter((_, i) => i !== index) })
                        }
                      >
                        Remove {def.items?.noun} {index + 1}
                      </Button>
                    </fieldset>
                  ))}
                  <Button
                    variant="secondary"
                    onClick={() => {
                      update({ ...state, items: [...state.items, emptyItem(def)] });
                      focusNewItem.current = true;
                    }}
                  >
                    Add a {def.items.noun}
                  </Button>
                </div>
              )}

              <div className="section-editor__actions">
                {savedId === section.id && (
                  <p className="section-editor__saved" role="status">
                    Saved
                  </p>
                )}
                <Button variant="secondary" disabled={!dirty(section.id)} onClick={discard}>
                  Discard changes
                </Button>
                <Button type="submit" loading={saving} disabled={!dirty(section.id)}>
                  Save section
                </Button>
              </div>
            </form>
          ) : (
            <p className="section-editor__empty">There is nothing to edit yet.</p>
          )}
        </div>

        <footer className="section-editor__footer">
          <Button variant="secondary" onClick={onClose}>
            Done
          </Button>
        </footer>
      </div>
    </div>
  );
}

interface FieldProps {
  idPrefix: string;
  field: FieldDef;
  value: string;
  error: string | undefined;
  onChange: (value: string) => void;
}

function Field({ idPrefix, field, value, error, onChange }: FieldProps) {
  const id = `${idPrefix}-${field.key}`;
  const hintId = field.hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;

  if (field.kind === "checkbox") {
    return (
      <div className="form-field section-editor__check">
        <input
          id={id}
          type="checkbox"
          checked={value === "true"}
          onChange={(event) => onChange(event.target.checked ? "true" : "")}
        />
        <label htmlFor={id}>{field.label}</label>
      </div>
    );
  }

  const multiline = field.kind === "textarea" || field.kind === "lines";
  const shared = {
    id,
    className: "text-input",
    value,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": describedBy,
    "aria-required": field.required || undefined,
  };
  return (
    <div className="form-field">
      <label className="form-field__label" htmlFor={id}>
        {field.label}
        {field.required ? "" : " (optional)"}
      </label>
      {multiline ? (
        <textarea
          {...shared}
          rows={field.kind === "lines" ? 6 : 4}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <input {...shared} type="text" onChange={(event) => onChange(event.target.value)} />
      )}
      {field.hint && (
        <p className="form-field__hint" id={hintId}>
          {field.hint}
        </p>
      )}
      {error && (
        <p className="form-field__error" id={errorId}>
          {error}
        </p>
      )}
    </div>
  );
}
