import type { WebsiteStatus } from "@proofolio/contract-types";
import { useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router";
import { api, isApiError } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { announceSitesChanged } from "../../sitesChanged.ts";
import { useTemplatePalette } from "../template-picker/useTemplateSample.ts";
import { ConfirmDelete } from "./ConfirmDelete.tsx";
import { useMySites, type MySitesClient, type WebsiteSummary } from "./useMySites.ts";
import "./MySites.css";

export interface MySitesProps {
  /** Only for tests and stories. Defaults to the app's Core Backend client. Pass a stable one. */
  client?: MySitesClient;
  /** The page heading, shown at the top with the site counts and the create button. */
  heading?: ReactNode;
}

/**
 * Router state the preview page reads when it is opened from My sites. `jobId` saves the
 * publish dialog a GET /api/websites lookup; `publishFailed` shows the retry notice.
 */
export interface PreviewLinkState {
  jobId: string;
  publishFailed?: true;
  slug?: string;
}

type Tone = "progress" | "ready" | "success" | "danger" | "neutral";

/** Every WebsiteStatus (Failure Handling Design §6.3) gets a text label; colour only repeats it. */
const STATUS: Record<WebsiteStatus, { label: string; tone: Tone }> = {
  GENERATING: { label: "Building", tone: "progress" },
  GENERATION_FAILED: { label: "Build failed", tone: "danger" },
  PREVIEW_READY: { label: "Ready to preview", tone: "ready" },
  PUBLISHING: { label: "Publishing", tone: "progress" },
  PUBLISH_FAILED: { label: "Publish failed", tone: "danger" },
  PUBLISHED: { label: "Live", tone: "success" },
  UNPUBLISHED: { label: "Offline", tone: "neutral" },
};

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function previewPath(site: WebsiteSummary) {
  return `/websites/${encodeURIComponent(site.websiteId)}/preview`;
}

function jobPath(site: WebsiteSummary) {
  return `/jobs/${encodeURIComponent(site.jobId)}`;
}

/** The next step for a site, by status (FE-34). */
function SiteAction({ site, titleId }: { site: WebsiteSummary; titleId: string }) {
  // aria-describedby ties each repeated link text ("Open preview") to its card's title.
  switch (site.status) {
    case "GENERATING":
      return (
        <Link
          className="scene-button scene-button--ghost"
          to={jobPath(site)}
          aria-describedby={titleId}
        >
          View progress
        </Link>
      );
    case "GENERATION_FAILED":
      return (
        <>
          <p className="my-sites__note">We couldn't build this site.</p>
          <Link
            className="scene-button scene-button--ghost"
            to={jobPath(site)}
            aria-describedby={titleId}
          >
            See what went wrong
          </Link>
        </>
      );
    case "PREVIEW_READY":
      return (
        <Link
          className="scene-button"
          to={previewPath(site)}
          // An unpublished site keeps its address: the publish dialog starts with it.
          state={
            {
              jobId: site.jobId,
              ...(site.slug ? { slug: site.slug } : {}),
            } satisfies PreviewLinkState
          }
          aria-describedby={titleId}
        >
          Open preview
        </Link>
      );
    case "PUBLISHING":
      return (
        <p className="my-sites__progress" role="status">
          <span className="my-sites__spinner" aria-hidden="true" />
          Publishing your site…
        </p>
      );
    case "PUBLISH_FAILED":
      return (
        <>
          <p className="my-sites__note">Publishing didn't finish. Your draft is safe.</p>
          <Link
            className="scene-button"
            to={previewPath(site)}
            state={
              {
                jobId: site.jobId,
                publishFailed: true,
                ...(site.slug ? { slug: site.slug } : {}),
              } satisfies PreviewLinkState
            }
            aria-describedby={titleId}
          >
            Open preview and retry
          </Link>
        </>
      );
    case "PUBLISHED":
      return site.url ? (
        <a
          className="my-sites__live-url"
          href={site.url}
          target="_blank"
          rel="noopener noreferrer"
          aria-describedby={titleId}
        >
          {site.url}
          <span className="visually-hidden"> (opens in a new tab)</span>
        </a>
      ) : null;
    case "UNPUBLISHED":
      return <p className="my-sites__note">This site is no longer online.</p>;
  }
}

function SiteCard({
  site,
  templateName,
  index,
  busy,
  onUnpublish,
  onDelete,
}: {
  site: WebsiteSummary;
  templateName: string;
  index: number;
  /** A change to some site is being sent; no second one can start. */
  busy: boolean;
  onUnpublish: () => void;
  onDelete: () => void;
}) {
  const titleId = `site-${site.websiteId}-title`;
  const { label, tone } = STATUS[site.status];
  const updated = new Date(site.updatedAt);
  const palette = useTemplatePalette(site.templateId);
  const name = site.slug ?? templateName;
  const style = {
    animationDelay: `${index * 70}ms`,
    ...(palette
      ? {
          "--cover-bg": palette.background,
          "--cover-ink": palette.ink,
          "--cover-accent": palette.accent,
        }
      : {}),
  } as CSSProperties;
  return (
    <li className={`my-sites__card my-sites__card--${tone}`} style={style}>
      {/* A cover in the site's template colours, with its initial set huge. */}
      <div className="my-sites__cover" aria-hidden="true">
        <span className="my-sites__cover-initial">{name.charAt(0)}</span>
        {/* Drawn from the attribute, so the template name is not read or matched twice. */}
        <span className="my-sites__cover-template" data-label={templateName} />
      </div>
      <article aria-labelledby={titleId}>
        <div className="my-sites__card-header">
          <h2 id={titleId} className="my-sites__card-title">
            {site.slug ?? templateName}
          </h2>
          <span className={`my-sites__badge my-sites__badge--${tone}`}>
            <span className="visually-hidden">Status: </span>
            {label}
          </span>
        </div>
        <dl className="my-sites__meta">
          <div>
            <dt>Template</dt>
            <dd>{templateName}</dd>
          </div>
          <div>
            <dt>Last updated</dt>
            <dd>
              <time dateTime={site.updatedAt}>
                {Number.isNaN(updated.getTime()) ? site.updatedAt : dateFormat.format(updated)}
              </time>
            </dd>
          </div>
        </dl>
        <div className="my-sites__actions">
          <SiteAction site={site} titleId={titleId} />
        </div>
        {/* The server refuses changes while a site is being built or published. */}
        {site.status !== "GENERATING" && site.status !== "PUBLISHING" && (
          <div className="my-sites__manage">
            {site.status === "PUBLISHED" && (
              <button
                type="button"
                className="scene-button scene-button--ghost"
                disabled={busy}
                onClick={onUnpublish}
                aria-describedby={titleId}
              >
                Unpublish
              </button>
            )}
            <button
              type="button"
              className="scene-button scene-button--ghost my-sites__delete"
              disabled={busy}
              onClick={onDelete}
              aria-describedby={titleId}
            >
              Delete
            </button>
          </div>
        )}
      </article>
    </li>
  );
}

/**
 * The signed-in user's websites (FE-34, GET /api/websites, HTTP API Contracts §3.6): one card
 * per site with template, status and last update, and the next step for its status. A live
 * site can be unpublished and a site can be deleted (§3.7, §3.8). Out of version 1: rename.
 */
export function MySites({ client = api, heading }: MySitesProps) {
  const { state, reload, refresh } = useMySites(client);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [toDelete, setToDelete] = useState<WebsiteSummary | null>(null);

  async function change(request: () => Promise<unknown>) {
    setBusy(true);
    setFailure(null);
    try {
      await request();
    } catch (error) {
      setFailure(isApiError(error) ? error.message : "That didn't work. Please try again.");
    } finally {
      setBusy(false);
      setToDelete(null);
      // Also after a failure: the list may be out of date.
      refresh();
      announceSitesChanged();
    }
  }
  const sites = state.kind === "ready" ? state.websites : [];
  const live = sites.filter((site) => site.status === "PUBLISHED").length;

  const hero = (
    <header className="my-sites__hero">
      <div className="my-sites__hero-text">
        <p className="scene-eyebrow" aria-hidden="true">
          <span className="scene-eyebrow__star">✱</span>
          <span>Your portfolio sites</span>
          <span className="scene-eyebrow__rule" />
          <span>{String(sites.length).padStart(2, "0")}</span>
        </p>
        {heading}
        {state.kind === "ready" && sites.length > 0 && (
          <p className="my-sites__summary">
            <strong>{live}</strong> live <span aria-hidden="true">·</span>{" "}
            <strong>{sites.length}</strong> {sites.length === 1 ? "site" : "sites"} in total
          </p>
        )}
      </div>
      {state.kind === "ready" && sites.length > 0 && (
        <Link className="scene-button" to="/new">
          Create another site
        </Link>
      )}
    </header>
  );

  if (state.kind === "loading") {
    return (
      <>
        {hero}
        <p className="my-sites__loading" role="status">
          Loading your sites…
        </p>
      </>
    );
  }

  if (state.kind === "error") {
    return (
      <section className="my-sites">
        {hero}
        <ErrorBanner
          message={state.message}
          {...(state.requestId ? { requestId: state.requestId } : {})}
        />
        <div>
          <Button variant="secondary" onClick={reload}>
            Try again
          </Button>
        </div>
      </section>
    );
  }

  if (state.websites.length === 0) {
    return (
      <section className="my-sites">
        {hero}
        {failure !== null && <ErrorBanner message={failure} />}
        <div className="my-sites__empty" aria-labelledby="my-sites-empty-title">
          <h2 id="my-sites-empty-title">You don't have a site yet</h2>
          <p>
            Upload your CV and we'll build a portfolio site you can preview before it goes live.
          </p>
          <div>
            <Link className="scene-button" to="/new">
              Create your site
            </Link>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="my-sites">
      {hero}
      {state.problem !== null && (
        <p className="my-sites__problem" role="status">
          We couldn't refresh your sites. We'll keep trying.
        </p>
      )}
      {failure !== null && <ErrorBanner message={failure} />}
      <ul className="my-sites__list">
        {state.websites.map((site, index) => (
          <SiteCard
            key={site.websiteId}
            index={index}
            site={site}
            templateName={state.templateNames.get(site.templateId) ?? site.templateId}
            busy={busy}
            onUnpublish={() => void change(() => client.unpublishWebsite(site.websiteId))}
            onDelete={() => setToDelete(site)}
          />
        ))}
      </ul>
      {toDelete !== null && (
        <ConfirmDelete
          name={toDelete.slug ?? state.templateNames.get(toDelete.templateId) ?? "this site"}
          live={toDelete.status === "PUBLISHED"}
          busy={busy}
          onCancel={() => setToDelete(null)}
          onConfirm={() => void change(() => client.deleteWebsite(toDelete.websiteId))}
        />
      )}
    </section>
  );
}
