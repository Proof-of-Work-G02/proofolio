import type { SectionType, TemplateListResponse } from "@proofolio/contract-types";
import { useCallback, useEffect, useId, useState } from "react";
import { api, isApiError, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";

export type TemplateSummary = TemplateListResponse["templates"][number];

export interface TemplatePickerProps {
  /** The selected template id (`templateId` of POST /api/jobs), or null when none is picked. */
  value: string | null;
  /** Called with the id of the template the user picks. */
  onChange: (templateId: string) => void;
  /** Shown as the group's legend. */
  label?: string;
  /** Validation message from the parent form, for example from a 422 on `templateId`. */
  error?: string;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "listTemplates">;
}

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string; requestId: string | null }
  | { status: "ready"; templates: TemplateSummary[] };

const SKELETON_CARDS = 2;

/**
 * The template's thumbnail. `thumbnailUrl` points at the platform's static CDN
 * (Template System Spec §7), which does not exist in the local Compose stack. When it fails to
 * load, the same path is tried once on the app's own origin, where `public/templates/` holds
 * a copy of every thumbnail.
 */
function TemplateThumbnail({ url }: { url: string }) {
  const [src, setSrc] = useState(url);
  return (
    <img
      className="template-card__thumbnail"
      src={src}
      alt=""
      loading="lazy"
      onError={() => {
        let fallback: string | null = null;
        try {
          fallback = new URL(url).pathname;
        } catch {
          // A relative thumbnailUrl is already served from the app's own origin.
        }
        if (fallback !== null && fallback !== src) setSrc(fallback);
      }}
    />
  );
}

/** "EXPERIENCE" -> "Experience". Section types are the contract's upper-case enum. */
function sectionLabel(section: SectionType) {
  return section.charAt(0) + section.slice(1).toLowerCase();
}

function toErrorState(error: unknown): LoadState {
  if (isApiError(error)) {
    return { status: "error", message: error.message, requestId: error.requestId };
  }
  if (error instanceof Error) return { status: "error", message: error.message, requestId: null };
  return { status: "error", message: "We could not load the templates.", requestId: null };
}

/**
 * Grid of the templates from GET /api/templates (Template System Spec §7). One can be picked at
 * a time; the chosen `id` is what the source submission form sends as `templateId`.
 *
 * Controlled: the parent owns `value` and updates it from `onChange`. The list is fetched on
 * mount and again whenever `client` changes, so pass a stable client.
 */
export function TemplatePicker({
  value,
  onChange,
  label = "Choose a template",
  error,
  client = api,
}: TemplatePickerProps) {
  const groupName = useId();
  const errorId = `${groupName}-error`;
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    client.listTemplates({ signal: controller.signal }).then(
      (response) => setState({ status: "ready", templates: response.templates }),
      (reason: unknown) => {
        if (!controller.signal.aborted) setState(toErrorState(reason));
      },
    );
    return () => controller.abort();
  }, [client, attempt]);

  const retry = useCallback(() => {
    setState({ status: "loading" });
    setAttempt((count) => count + 1);
  }, []);

  if (state.status === "loading") {
    return (
      <div className="template-picker" aria-busy="true">
        <p className="template-picker__legend">{label}</p>
        <p className="visually-hidden" role="status">
          Loading templates
        </p>
        <div className="template-picker__grid" aria-hidden="true">
          {Array.from({ length: SKELETON_CARDS }, (_, index) => (
            <div key={index} className="template-card template-card--skeleton">
              <div className="template-card__thumbnail skeleton" />
              <div className="skeleton skeleton--line" />
              <div className="skeleton skeleton--line skeleton--short" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="template-picker">
        <p className="template-picker__legend">{label}</p>
        <ErrorBanner
          message={state.message}
          {...(state.requestId ? { requestId: state.requestId } : {})}
        />
        <Button variant="secondary" className="template-picker__retry" onClick={retry}>
          Retry
        </Button>
      </div>
    );
  }

  if (state.templates.length === 0) {
    return (
      <div className="template-picker">
        <p className="template-picker__legend">{label}</p>
        <p className="template-picker__empty" role="status">
          No templates are available right now. Please try again later.
        </p>
      </div>
    );
  }

  return (
    <fieldset
      className="template-picker"
      aria-invalid={error ? true : undefined}
      aria-describedby={error ? errorId : undefined}
    >
      <legend className="template-picker__legend">{label}</legend>
      {error && (
        <p className="template-picker__error" id={errorId}>
          {error}
        </p>
      )}
      <div className="template-picker__grid">
        {state.templates.map((template) => {
          const inputId = `${groupName}-${template.id}`;
          const selected = template.id === value;
          return (
            <div
              key={template.id}
              className={["template-card", selected && "template-card--selected"]
                .filter(Boolean)
                .join(" ")}
            >
              <input
                className="template-card__radio"
                type="radio"
                id={inputId}
                name={groupName}
                value={template.id}
                checked={selected}
                onChange={() => onChange(template.id)}
                aria-describedby={`${inputId}-details`}
              />
              <label className="template-card__label" htmlFor={inputId}>
                <TemplateThumbnail url={template.thumbnailUrl} />
                <span className="template-card__name">{template.name}</span>
              </label>
              <div className="template-card__details" id={`${inputId}-details`}>
                <p className="template-card__description">{template.description}</p>
                {template.sections.required.length > 0 && (
                  <p className="template-card__sections">
                    Needs: {template.sections.required.map(sectionLabel).join(", ")}
                  </p>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </fieldset>
  );
}
