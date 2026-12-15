import type { WebsiteStatus } from "@proofolio/contract-types";
import { Link } from "react-router";
import { api } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { useMySites, type MySitesClient, type WebsiteSummary } from "./useMySites.ts";
import "./MySites.css";

export interface MySitesProps {
  /** Only for tests and stories. Defaults to the app's Core Backend client. Pass a stable one. */
  client?: MySitesClient;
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
        <Link className="button button--secondary" to={jobPath(site)} aria-describedby={titleId}>
          View progress
        </Link>
      );
    case "GENERATION_FAILED":
      return (
        <>
          <p className="my-sites__note">We couldn't build this site.</p>
          <Link className="button button--secondary" to={jobPath(site)} aria-describedby={titleId}>
            See what went wrong
          </Link>
        </>
      );
    case "PREVIEW_READY":
      return (
        <Link
          className="button button--primary"
          to={previewPath(site)}
          state={{ jobId: site.jobId } satisfies PreviewLinkState}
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
            className="button button--primary"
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

function SiteCard({ site, templateName }: { site: WebsiteSummary; templateName: string }) {
  const titleId = `site-${site.websiteId}-title`;
  const { label, tone } = STATUS[site.status];
  const updated = new Date(site.updatedAt);
  return (
    <li className="my-sites__card">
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
      </article>
    </li>
  );
}

/**
 * The signed-in user's websites (FE-34, GET /api/websites, HTTP API Contracts §3.6): one card
 * per site with template, status and last update, and the next step for its status. Out of
 * version 1: delete, unpublish, rename.
 */
export function MySites({ client = api }: MySitesProps) {
  const { state, reload } = useMySites(client);

  if (state.kind === "loading") {
    return <p role="status">Loading your sites…</p>;
  }

  if (state.kind === "error") {
    return (
      <section className="my-sites">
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
      <section className="my-sites my-sites__empty" aria-labelledby="my-sites-empty-title">
        <h2 id="my-sites-empty-title">You don't have a site yet</h2>
        <p>Upload your CV and we'll build a portfolio site you can preview before it goes live.</p>
        <div>
          <Link className="button button--primary" to="/new">
            Create your site
          </Link>
        </div>
      </section>
    );
  }

  return (
    <section className="my-sites">
      {state.problem !== null && (
        <p className="my-sites__problem" role="status">
          We couldn't refresh your sites. We'll keep trying.
        </p>
      )}
      <div>
        <Link className="button button--secondary" to="/new">
          Create another site
        </Link>
      </div>
      <ul className="my-sites__list">
        {state.websites.map((site) => (
          <SiteCard
            key={site.websiteId}
            site={site}
            templateName={state.templateNames.get(site.templateId) ?? site.templateId}
          />
        ))}
      </ul>
    </section>
  );
}
