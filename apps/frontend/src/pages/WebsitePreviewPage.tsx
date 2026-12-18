import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useParams } from "react-router";
import { Button } from "../components/Button.tsx";
import { ErrorBanner } from "../components/ErrorBanner.tsx";
import { RisingLetters, SceneBackdrop } from "../components/SceneBackdrop.tsx";
import {
  PublishDialog,
  type PublishFailure,
  type PublishSuccess,
} from "../features/publish-dialog/PublishDialog.tsx";
import { WebsitePreview } from "../features/website-preview/WebsitePreview.tsx";
import { HOME_PATH } from "../homePath.ts";
import { announceSitesChanged } from "../sitesChanged.ts";
import "./WebsitePreviewPage.css";

function readJobId(state: unknown): string | undefined {
  if (typeof state === "object" && state !== null && "jobId" in state) {
    const { jobId } = state;
    if (typeof jobId === "string" && jobId.length > 0) return jobId;
  }
  return undefined;
}

/** An unpublished site's address, handed over by My sites. */
function readSlug(state: unknown): string {
  if (typeof state !== "object" || state === null || !("slug" in state)) return "";
  return typeof state.slug === "string" ? state.slug : "";
}

/** Message shown when My sites (FE-34) sends a PUBLISH_FAILED site here to retry. */
const EARLIER_PUBLISH_FAILED = "Your last publish didn't finish. Your draft is safe.";

/** My sites hands over `publishFailed` (and the reserved `slug`) for a PUBLISH_FAILED site. */
function readEarlierFailure(state: unknown): PublishFailure | null {
  if (typeof state !== "object" || state === null || !("publishFailed" in state)) return null;
  if (state.publishFailed !== true) return null;
  const slug = "slug" in state && typeof state.slug === "string" ? state.slug : "";
  return { slug, message: EARLIER_PUBLISH_FAILED, detail: null };
}

interface WorkspaceProps {
  websiteId: string;
  initialJobId?: string;
  earlierFailure?: PublishFailure | null;
  reservedSlug?: string;
}

function WebsitePreviewWorkspace({
  websiteId,
  initialJobId,
  earlierFailure = null,
  reservedSlug = "",
}: WorkspaceProps) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [lastSlug, setLastSlug] = useState(earlierFailure?.slug ?? reservedSlug);
  const [publishFailure, setPublishFailure] = useState<PublishFailure | null>(earlierFailure);
  const [published, setPublished] = useState<PublishSuccess | null>(null);
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, []);

  function handleOpenDialog() {
    setPublishFailure(null);
    setDialogOpen(true);
  }

  async function handleCopy(url: string) {
    if (!navigator.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      if (copyTimerRef.current !== null) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => {
        copyTimerRef.current = null;
        setCopied(false);
      }, 2_000);
    } catch {
      // Clipboard access can be denied in restricted contexts; link stays clickable above.
    }
  }

  return (
    <div className="scene-page website-preview-page">
      <SceneBackdrop word="Preview" />
      <div className="website-preview-page__head">
        {/* Leave without publishing. The draft stays saved and is listed in My sites. */}
        <Link
          className="scene-button scene-button--ghost website-preview-page__back"
          to={HOME_PATH}
        >
          <span aria-hidden="true">←</span> Back to my sites
        </Link>
        <p className="scene-eyebrow" aria-hidden="true">
          <span className="scene-eyebrow__star">✱</span>
          <span>Step 4</span>
          <span className="scene-eyebrow__rule" />
          <span>Preview</span>
        </p>
        <h1 className="scene-title scene-title--one-line" aria-label="Preview your website">
          <span>
            <RisingLetters text="Preview your" />
          </span>{" "}
          <span className="scene-title__outline">
            <RisingLetters text="website" step={45} />
          </span>
        </h1>
      </div>

      {publishFailure !== null && !dialogOpen && (
        <div className="website-preview-page__notice">
          <ErrorBanner
            message={
              publishFailure.detail
                ? `${publishFailure.message} ${publishFailure.detail}`
                : publishFailure.message
            }
          />
          <div className="website-preview-page__actions">
            <Button onClick={handleOpenDialog}>Try again</Button>
          </div>
        </div>
      )}

      {published !== null && !dialogOpen && (
        <section className="website-preview-page__published" role="status">
          <div className="website-preview-page__published-text">
            <strong>Your website is live:</strong>{" "}
            <a href={published.url} target="_blank" rel="noopener noreferrer">
              {published.url}
            </a>
          </div>
          <Button variant="secondary" onClick={() => void handleCopy(published.url)}>
            {copied ? "Copied" : "Copy"}
          </Button>
        </section>
      )}

      <WebsitePreview websiteId={websiteId} onPublish={handleOpenDialog} />

      {dialogOpen && (
        <PublishDialog
          websiteId={websiteId}
          initialSlug={lastSlug}
          {...(initialJobId ? { initialJobId } : {})}
          onClose={() => setDialogOpen(false)}
          onPublished={(result) => {
            setPublished(result);
            announceSitesChanged();
            setLastSlug(result.slug);
          }}
          onPublishFailed={(failure) => {
            setDialogOpen(false);
            setPublishFailure(failure);
            setLastSlug(failure.slug);
          }}
        />
      )}
    </div>
  );
}

export function WebsitePreviewPage() {
  const { websiteId = "" } = useParams();
  const location = useLocation();
  const initialJobId = readJobId(location.state);
  const earlierFailure = readEarlierFailure(location.state);

  return (
    <WebsitePreviewWorkspace
      key={websiteId}
      websiteId={websiteId}
      {...(initialJobId ? { initialJobId } : {})}
      earlierFailure={earlierFailure}
      reservedSlug={readSlug(location.state)}
    />
  );
}
