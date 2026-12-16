import type { SectionType, TemplateListResponse } from "@proofolio/contract-types";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent,
  type ReactNode,
  type SyntheticEvent,
} from "react";
import { api, isApiError, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { useTemplateSample, type TemplatePalette } from "./useTemplateSample.ts";
import "./TemplatePicker.css";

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
  /** Buttons shown under the template's description, for example the form's submit button. */
  actions?: ReactNode;
  /** Picks the first template as soon as the list loads, when nothing is picked yet. */
  selectFirst?: boolean;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "listTemplates">;
}

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string; requestId: string | null }
  | { status: "ready"; templates: TemplateSummary[] };

const SKELETON_CARDS = 3;
/** A horizontal drag longer than this (in CSS pixels) moves to the next or previous template. */
const SWIPE_THRESHOLD = 48;
/** The sample is rendered at a desktop width, then scaled down to fit the stage. */
const FRAME_WIDTH = 1280;
const FRAME_HEIGHT = 800;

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
 * The app ships every released template's thumbnail under public/templates/. When the
 * `thumbnailUrl` from the API does not load (the local stack has no static host), use that copy.
 */
const bundledThumbnail = (template: TemplateSummary) =>
  `/templates/${encodeURIComponent(template.id)}/${encodeURIComponent(template.version)}/thumbnail.webp`;

function fallBackToBundledThumbnail(template: TemplateSummary) {
  return (event: SyntheticEvent<HTMLImageElement>) => {
    const image = event.currentTarget;
    const fallback = bundledThumbnail(template);
    if (!image.src.endsWith(fallback)) image.src = fallback;
  };
}

const pad = (value: number) => String(value).padStart(2, "0");

/**
 * Puts the shown template's colours on the document root while the showcase is on screen, so the
 * whole page (header included) takes them on, not only the showcase.
 */
function usePagePalette(palette: TemplatePalette | null) {
  useEffect(() => {
    if (!palette) return;
    const root = document.documentElement.style;
    root.setProperty("--showcase-bg", palette.background);
    root.setProperty("--showcase-ink", palette.ink);
    root.setProperty("--showcase-accent", palette.accent);
  }, [palette]);

  useEffect(
    () => () => {
      const root = document.documentElement.style;
      root.removeProperty("--showcase-bg");
      root.removeProperty("--showcase-ink");
      root.removeProperty("--showcase-accent");
    },
    [],
  );
}

/** Height of the fake browser's address bar, in CSS pixels. */
const BROWSER_BAR = 34;

/**
 * The sample site, rendered at desktop width and scaled to fit the space it is given, in width
 * and in height, so the whole step fits on one screen. Tilts a little toward the pointer.
 */
function SamplePreview({ template }: { template: TemplateSummary }) {
  const sample = useTemplateSample(template.id, template.version);
  const slotRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });

  useLayoutEffect(() => {
    const slot = slotRef.current;
    if (!slot) return;
    const update = () => {
      const byWidth = slot.clientWidth / FRAME_WIDTH;
      // A slot with no height of its own (narrow screens, normal flow) sizes by width alone.
      const byHeight =
        slot.clientHeight > 0 ? (slot.clientHeight - BROWSER_BAR) / FRAME_HEIGHT : byWidth;
      setScale(Math.max(0.15, Math.min(byWidth, byHeight)));
    };
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(slot);
    return () => observer.disconnect();
  }, []);

  const width = FRAME_WIDTH * scale;

  return (
    <div
      ref={slotRef}
      className="template-showcase__slot"
      onPointerMove={(event) => {
        if (event.pointerType !== "mouse") return;
        const box = event.currentTarget.getBoundingClientRect();
        setTilt({
          x: ((event.clientX - box.left) / box.width - 0.5) * 2,
          y: ((event.clientY - box.top) / box.height - 0.5) * 2,
        });
      }}
      onPointerLeave={() => setTilt({ x: 0, y: 0 })}
    >
      <div
        className="template-showcase__browser"
        style={
          {
            width: `${width}px`,
            "--tilt-x": tilt.x.toFixed(3),
            "--tilt-y": tilt.y.toFixed(3),
          } as CSSProperties
        }
      >
        <div className="template-showcase__browser-bar" aria-hidden="true">
          <span />
          <span />
          <span />
          <p>your-name.proofolio.site</p>
        </div>
        <div
          className="template-showcase__viewport"
          style={{ height: `${FRAME_HEIGHT * scale}px` }}
        >
          {sample.kind === "ready" && scale > 0 ? (
            <iframe
              key={`${template.id}@${template.version}`}
              className="template-showcase__frame"
              title={`${template.name} template with sample content`}
              // Same lock-down as the website preview: the sample is rendered like a real draft.
              sandbox=""
              referrerPolicy="no-referrer"
              srcDoc={sample.srcDoc}
              tabIndex={-1}
              style={{
                width: `${FRAME_WIDTH}px`,
                height: `${FRAME_HEIGHT}px`,
                transform: `scale(${scale})`,
              }}
            />
          ) : sample.kind === "unavailable" ? (
            <img
              className="template-showcase__fallback"
              src={template.thumbnailUrl}
              alt=""
              onError={fallBackToBundledThumbnail(template)}
            />
          ) : (
            <div className="template-showcase__placeholder skeleton" />
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * A tile shows the top of the sample at a narrow width (the templates are responsive), so the
 * page reads at card size; cut to a portrait card.
 */
const TILE_FRAME_WIDTH = 520;
const TILE_FRAME_HEIGHT = Math.round((TILE_FRAME_WIDTH * 4) / 3);

/**
 * A small live preview for a tile in the bar: the same sample site as the big preview, scaled
 * down. Until it is ready, or if this build cannot render the template, the thumbnail shows.
 */
function TilePreview({ template }: { template: TemplateSummary }) {
  const sample = useTemplateSample(template.id, template.version);
  const boxRef = useRef<HTMLSpanElement>(null);
  const [scale, setScale] = useState(0);

  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    const update = () => setScale(box.clientWidth / TILE_FRAME_WIDTH);
    update();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(update);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  return (
    <span ref={boxRef} className="template-card__thumbnail template-card__preview">
      {sample.kind === "ready" && scale > 0 ? (
        <iframe
          className="template-card__frame"
          title={`${template.name} preview`}
          aria-hidden="true"
          sandbox=""
          referrerPolicy="no-referrer"
          srcDoc={sample.srcDoc}
          tabIndex={-1}
          loading="lazy"
          style={{
            width: `${TILE_FRAME_WIDTH}px`,
            height: `${TILE_FRAME_HEIGHT}px`,
            transform: `scale(${scale})`,
          }}
        />
      ) : (
        <img
          className="template-card__image"
          src={template.thumbnailUrl}
          alt=""
          draggable={false}
          onError={fallBackToBundledThumbnail(template)}
        />
      )}
    </span>
  );
}

/**
 * The template step (Template System Spec §7): the templates from GET /api/templates shown one
 * at a time, each as a live sample site, with a bar of all of them below to swipe or click
 * through. The shown template is the picked one; its `id` is what the source submission form
 * sends as `templateId`.
 *
 * Controlled: the parent owns `value` and updates it from `onChange`. The list is fetched on
 * mount and again whenever `client` changes, so pass a stable client.
 */
export function TemplatePicker({
  value,
  onChange,
  label = "Choose a template",
  error,
  selectFirst = false,
  actions,
  client = api,
}: TemplatePickerProps) {
  const groupName = useId();
  const errorId = `${groupName}-error`;
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const swipeStart = useRef<number | null>(null);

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

  const templates = state.status === "ready" ? state.templates : [];
  const firstId = templates[0]?.id;
  useEffect(() => {
    if (selectFirst && value === null && firstId) onChange(firstId);
  }, [selectFirst, value, firstId, onChange]);

  const selectedIndex = templates.findIndex((template) => template.id === value);
  const shownIndex = selectedIndex === -1 ? 0 : selectedIndex;
  const shown = templates[shownIndex];
  const shownSample = useTemplateSample(shown?.id ?? null, shown?.version ?? null);
  const palette = shownSample.kind === "ready" ? shownSample.palette : null;
  usePagePalette(palette);

  if (state.status === "loading") {
    return (
      <div className="template-showcase template-showcase--loading" aria-busy="true">
        <p className="template-showcase__legend">{label}</p>
        <p className="visually-hidden" role="status">
          Loading templates
        </p>
        <div className="template-showcase__rail" aria-hidden="true">
          {Array.from({ length: SKELETON_CARDS }, (_, index) => (
            <div key={index} className="template-card template-card--skeleton">
              <div className="template-card__thumbnail skeleton" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (state.status === "error") {
    return (
      <div className="template-showcase template-showcase--message">
        <p className="template-showcase__legend">{label}</p>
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

  if (!shown) {
    return (
      <div className="template-showcase template-showcase--message">
        <p className="template-showcase__legend">{label}</p>
        <p className="template-picker__empty" role="status">
          No templates are available right now. Please try again later.
        </p>
      </div>
    );
  }

  const count = templates.length;
  const step = (delta: number) => {
    const next = templates[(shownIndex + delta + count) % count];
    if (next) onChange(next.id);
  };

  function handlePointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    swipeStart.current = event.clientX;
  }

  function handlePointerUp(event: PointerEvent<HTMLDivElement>) {
    const start = swipeStart.current;
    swipeStart.current = null;
    if (start === null) return;
    const distance = event.clientX - start;
    if (Math.abs(distance) >= SWIPE_THRESHOLD) step(distance < 0 ? 1 : -1);
  }

  const titleId = `${groupName}-title`;

  return (
    <fieldset
      className="template-showcase"
      aria-invalid={error ? true : undefined}
      aria-describedby={error ? errorId : undefined}
    >
      <legend className="visually-hidden">{label}</legend>

      {/* The name again, huge and outlined, drifting behind everything. */}
      <div key={`ghost-${shown.id}`} className="template-showcase__ghost" aria-hidden="true">
        <span>{shown.name}</span>
        <span>{shown.name}</span>
      </div>

      <div className="template-showcase__hero">
        <div className="template-showcase__copy">
          <p className="template-showcase__eyebrow" aria-hidden="true">
            <span className="template-showcase__star">✱</span>
            <span>Design</span>
            <span className="template-showcase__rule" />
            <span>
              {pad(shownIndex + 1)} / {pad(count)}
            </span>
          </p>
          <h2
            key={shown.id}
            className="template-showcase__name"
            id={titleId}
            aria-live="polite"
            aria-label={shown.name}
          >
            {Array.from(shown.name).map((letter, index) => (
              <span
                key={index}
                className="template-showcase__letter"
                style={{ animationDelay: `${index * 35}ms` }}
              >
                {letter === " " ? "\u00a0" : letter}
              </span>
            ))}
          </h2>
          <p className="template-showcase__description">{shown.description}</p>
          {shown.sections.required.length > 0 && (
            <p className="template-showcase__needs">
              Needs: {shown.sections.required.map(sectionLabel).join(", ")}
            </p>
          )}
          {error && (
            <p className="template-picker__error" id={errorId}>
              {error}
            </p>
          )}
          {actions && <div className="template-showcase__actions">{actions}</div>}
        </div>

        {/* Swipe target: the sample frame cannot take pointer input, so the stage does. */}
        <div
          className="template-showcase__stage"
          onPointerDown={handlePointerDown}
          onPointerUp={handlePointerUp}
          onPointerCancel={() => {
            swipeStart.current = null;
          }}
        >
          <SamplePreview key={`${shown.id}@${shown.version}`} template={shown} />
          <p className="template-showcase__sample-note">
            Shown with sample content. Your site is built from your own CV.
          </p>
        </div>
      </div>

      <div className="template-showcase__bar">
        <button
          type="button"
          className="template-showcase__arrow"
          aria-label="Previous template"
          disabled={count < 2}
          onClick={() => step(-1)}
        >
          <span aria-hidden="true">←</span>
        </button>

        <div className="template-showcase__rail">
          {templates.map((template, index) => {
            const inputId = `${groupName}-${template.id}`;
            const selected = template.id === value;
            return (
              <div
                key={template.id}
                className={[
                  "template-card",
                  selected && "template-card--selected",
                  index === shownIndex && "template-card--shown",
                ]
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
                  <TilePreview template={template} />
                  <span className="template-card__name">{template.name}</span>
                </label>
                <div className="visually-hidden" id={`${inputId}-details`}>
                  {template.description}
                  {template.sections.required.length > 0 &&
                    ` Needs: ${template.sections.required.map(sectionLabel).join(", ")}`}
                </div>
              </div>
            );
          })}
        </div>

        <button
          type="button"
          className="template-showcase__arrow"
          aria-label="Next template"
          disabled={count < 2}
          onClick={() => step(1)}
        >
          <span aria-hidden="true">→</span>
        </button>
      </div>
    </fieldset>
  );
}
