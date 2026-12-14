import { useEffect, useRef, useState } from "react";
import { useLocation, useParams } from "react-router";
import { Button } from "../components/Button.tsx";
import { ErrorBanner } from "../components/ErrorBanner.tsx";
import {
  PublishDialog,
  type PublishFailure,
  type PublishSuccess,
} from "../features/publish-dialog/PublishDialog.tsx";
import { WebsitePreview } from "../features/website-preview/WebsitePreview.tsx";
import "./WebsitePreviewPage.css";

function readJobId(state: unknown): string | undefined {
  if (typeof state === "object" && state !== null && "jobId" in state) {
    const { jobId } = state;
    if (typeof jobId === "string" && jobId.length > 0) return jobId;
  }
  return undefined;
}

interface WorkspaceProps {
  websiteId: string;
  initialJobId?: string;
}

function WebsitePreviewWorkspace({ websiteId, initialJobId }: WorkspaceProps) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const [lastSlug, setLastSlug] = useState("");
  const [publishFailure, setPublishFailure] = useState<PublishFailure | null>(null);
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
    <>
      <h1>Preview your website</h1>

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
            setLastSlug(result.slug);
          }}
          onPublishFailed={(failure) => {
            setDialogOpen(false);
            setPublishFailure(failure);
            setLastSlug(failure.slug);
          }}
        />
      )}
    </>
  );
}

export function WebsitePreviewPage() {
  const { websiteId = "" } = useParams();
  const location = useLocation();
  const initialJobId = readJobId(location.state);

  return (
    <WebsitePreviewWorkspace
      key={websiteId}
      websiteId={websiteId}
      {...(initialJobId ? { initialJobId } : {})}
    />
  );
}
