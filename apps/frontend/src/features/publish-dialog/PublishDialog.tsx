import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { api, isApiError, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { TextInput } from "../../components/TextInput.tsx";
import { pollDelay } from "../job-progress/useJobPolling.ts";
import {
  formatSitePreview,
  MAX_SLUG_LENGTH,
  mapPublishError,
  PUBLIC_DOMAIN,
  validateSlug,
  type PublishBannerError,
} from "./validation.ts";
import "./PublishDialog.css";

export type PublishClient = Pick<ApiClient, "publishWebsite" | "listWebsites" | "getJob">;

export interface PublishSuccess {
  slug: string;
  url: string;
}

export interface PublishFailure {
  slug: string;
  message: string;
  detail: string | null;
}

export interface PublishDialogProps {
  websiteId: string;
  /** Handed over by the page that linked to preview (order 1). Otherwise looked up via GET /api/websites (order 2). */
  initialJobId?: string;
  /** Optional prefilled slug (for example when reopening via Try again after a failed publish). */
  initialSlug?: string;
  onClose: () => void;
  /** Called once publishing reaches PUBLISHED (via 200 response or job polling). */
  onPublished?: (result: PublishSuccess) => void;
  /**
   * Called when async publish polling reports failure (job returned to PREVIEW_READY or FAILED).
   * When provided (as on WebsitePreviewPage), the parent closes the dialog, shows
   * "Publishing failed, your draft is safe." and a Try again button that reopens this dialog.
   * When omitted (standalone tests/stories), PublishDialog shows the failed state inline with Try again.
   */
  onPublishFailed?: (failure: PublishFailure) => void;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: PublishClient;
}

type Phase =
  | { kind: "form" }
  | { kind: "submitting"; slug: string }
  | {
      kind: "publishing";
      slug: string;
      jobId: string | null;
      pollProblem: { message: string; requestId: string | null } | null;
    }
  | {
      kind: "lookup-error";
      slug: string;
      message: string;
      requestId: string | null;
      canRetry: boolean;
    }
  | { kind: "published"; slug: string; url: string }
  | { kind: "failed"; slug: string; message: string; detail: string | null };

const POLL_ERROR_MESSAGE = "We're having trouble checking the publish status. We'll keep trying.";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"]):not([disabled])';

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    .filter(
      (element) =>
        !element.hasAttribute("hidden") && element.closest("[aria-hidden='true']") === null,
    )
    .sort((a, b) => {
      const position = a.compareDocumentPosition(b);
      if ((position & Node.DOCUMENT_POSITION_FOLLOWING) !== 0) return -1;
      if ((position & Node.DOCUMENT_POSITION_PRECEDING) !== 0) return 1;
      return 0;
    });
}

/**
 * Dialog where the user chooses their subdomain slug and asynchronously publishes the draft
 * (FE-31, HTTP API Contracts §3.4, Decision D1).
 */
export function PublishDialog({
  websiteId,
  initialJobId,
  initialSlug = "",
  onClose,
  onPublished,
  onPublishFailed,
  client = api,
}: PublishDialogProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDivElement>(null);
  const resolvedJobIdRef = useRef<string | null>(initialJobId ?? null);
  const submittingRef = useRef(false);
  const activeRequestRef = useRef<AbortController | null>(null);
  const pollTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const unmountedRef = useRef(false);

  const onCloseRef = useRef(onClose);
  const onPublishedRef = useRef(onPublished);
  const onPublishFailedRef = useRef(onPublishFailed);

  useEffect(() => {
    onCloseRef.current = onClose;
    onPublishedRef.current = onPublished;
    onPublishFailedRef.current = onPublishFailed;
  });

  const [slug, setSlug] = useState(initialSlug);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [bannerError, setBannerError] = useState<PublishBannerError | null>(null);
  const [phase, setPhase] = useState<Phase>({ kind: "form" });
  const [copyStatus, setCopyStatus] = useState<"idle" | "copied" | "failed">("idle");
  const [focusTick, setFocusTick] = useState(0);

  const cancelAsyncWork = useCallback(() => {
    activeRequestRef.current?.abort();
    activeRequestRef.current = null;
    if (pollTimerRef.current !== null) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
      cancelAsyncWork();
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, [cancelAsyncWork]);

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const firstControl = dialogRef.current?.querySelector<HTMLElement>(
      "input:not(:disabled), button:not(:disabled), a[href]",
    );
    firstControl?.focus();
    return () => {
      previous?.focus();
    };
  }, []);

  useEffect(() => {
    if (focusTick === 0) return;
    const slugInput = dialogRef.current?.querySelector<HTMLInputElement>('input[name="slug"]');
    slugInput?.focus();
  }, [focusTick]);

  const phaseKind = phase.kind;
  useEffect(() => {
    if (phaseKind !== "publishing") return;
    dialogRef.current?.focus();
  }, [phaseKind]);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (phaseKind !== "submitting" && phaseKind !== "publishing") {
          onCloseRef.current();
        }
        return;
      }
      if (event.key !== "Tab") return;

      const dialog = dialogRef.current;
      if (!dialog) return;

      const focusable = getFocusableElements(dialog);
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (!first || !last) {
        event.preventDefault();
        dialog.focus();
        return;
      }

      const active = document.activeElement;
      if (!(active instanceof HTMLElement) || !dialog.contains(active)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }

      if (event.shiftKey) {
        if (active === first || active === dialog) {
          event.preventDefault();
          last.focus();
        }
        return;
      }

      if (active === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [phaseKind]);

  async function resolveJobAndPoll(publishedSlug: string, controller: AbortController) {
    const startedAt = Date.now();
    let jobId = resolvedJobIdRef.current;

    if (!jobId) {
      try {
        const list = await client.listWebsites({ signal: controller.signal });
        if (controller.signal.aborted || unmountedRef.current) return;
        const match = list.websites.find((site) => site.websiteId === websiteId);
        if (!match) {
          setPhase({
            kind: "lookup-error",
            slug: publishedSlug,
            message:
              "Publishing started, but we couldn't find the status of this website. Try again in a moment.",
            requestId: null,
            canRetry: true,
          });
          return;
        }
        jobId = match.jobId;
        resolvedJobIdRef.current = jobId;
      } catch (error) {
        if (controller.signal.aborted || unmountedRef.current) return;
        if (isApiError(error)) {
          const canRetry = error.status !== 401 && error.status !== 403 && error.status !== 404;
          setPhase({
            kind: "lookup-error",
            slug: publishedSlug,
            message: error.message,
            requestId: error.requestId,
            canRetry,
          });
          return;
        }
        setPhase({
          kind: "lookup-error",
          slug: publishedSlug,
          message:
            error instanceof Error
              ? error.message
              : "Could not check the publishing status. Please try again.",
          requestId: null,
          canRetry: true,
        });
        return;
      }
    }

    const activeJobId = jobId;
    if (!controller.signal.aborted && !unmountedRef.current) {
      setPhase({
        kind: "publishing",
        slug: publishedSlug,
        jobId: activeJobId,
        pollProblem: null,
      });
    }

    async function pollOnce() {
      if (controller.signal.aborted || unmountedRef.current) return;
      try {
        const job = await client.getJob(activeJobId, { signal: controller.signal });
        if (controller.signal.aborted || unmountedRef.current) return;

        if (job.status === "PUBLISHED") {
          const finalSlug = job.slug ?? publishedSlug;
          const finalUrl = job.url ?? `https://${finalSlug}.${PUBLIC_DOMAIN}`;
          setPhase({ kind: "published", slug: finalSlug, url: finalUrl });
          onPublishedRef.current?.({ slug: finalSlug, url: finalUrl });
          return;
        }

        if (job.status === "PREVIEW_READY") {
          const failure: PublishFailure = {
            slug: publishedSlug,
            message: "Publishing failed, your draft is safe.",
            detail: job.error?.message ?? null,
          };
          if (onPublishFailedRef.current) {
            onPublishFailedRef.current(failure);
          } else {
            setPhase({ kind: "failed", ...failure });
          }
          return;
        }

        if (job.status === "FAILED") {
          setPhase({
            kind: "lookup-error",
            slug: publishedSlug,
            message: job.error?.message
              ? `Publishing stopped because the job failed. ${job.error.message}`
              : "Publishing stopped because the job failed.",
            requestId: null,
            canRetry: false,
          });
          return;
        }

        setPhase({
          kind: "publishing",
          slug: publishedSlug,
          jobId: activeJobId,
          pollProblem: null,
        });
        scheduleNext();
      } catch (error) {
        if (controller.signal.aborted || unmountedRef.current) return;
        if (
          isApiError(error) &&
          (error.status === 401 || error.status === 403 || error.status === 404)
        ) {
          setPhase({
            kind: "lookup-error",
            slug: publishedSlug,
            message: error.status === 404 ? "We couldn't find this publishing job." : error.message,
            requestId: error.requestId,
            canRetry: false,
          });
          return;
        }
        setPhase({
          kind: "publishing",
          slug: publishedSlug,
          jobId: activeJobId,
          pollProblem: {
            message: POLL_ERROR_MESSAGE,
            requestId: isApiError(error) ? error.requestId : null,
          },
        });
        scheduleNext();
      }
    }

    function scheduleNext() {
      if (controller.signal.aborted || unmountedRef.current) return;
      const delay = pollDelay(Date.now() - startedAt);
      pollTimerRef.current = setTimeout(() => {
        pollTimerRef.current = null;
        void pollOnce();
      }, delay);
    }

    scheduleNext();
  }

  async function startPublish() {
    if (submittingRef.current) return;
    const validationError = validateSlug(slug);
    if (validationError) {
      setFieldError(validationError);
      setBannerError(null);
      setFocusTick((count) => count + 1);
      return;
    }

    submittingRef.current = true;
    cancelAsyncWork();
    const controller = new AbortController();
    activeRequestRef.current = controller;

    setFieldError(null);
    setBannerError(null);
    setCopyStatus("idle");
    setPhase({ kind: "submitting", slug });

    try {
      const response = await client.publishWebsite(
        websiteId,
        { slug },
        { signal: controller.signal },
      );
      submittingRef.current = false;
      if (controller.signal.aborted || unmountedRef.current) return;

      if (response.status === "PUBLISHED") {
        const finalUrl = response.url ?? `https://${response.slug}.${PUBLIC_DOMAIN}`;
        setPhase({ kind: "published", slug: response.slug, url: finalUrl });
        onPublishedRef.current?.({ slug: response.slug, url: finalUrl });
        return;
      }

      setPhase({
        kind: "publishing",
        slug: response.slug,
        jobId: resolvedJobIdRef.current,
        pollProblem: null,
      });
      await resolveJobAndPoll(response.slug, controller);
    } catch (error) {
      submittingRef.current = false;
      if (controller.signal.aborted || unmountedRef.current) return;
      const mapped = mapPublishError(error);
      setFieldError(mapped.fieldError);
      setBannerError(mapped.bannerError);
      setPhase({ kind: "form" });
      if (mapped.fieldError) {
        setFocusTick((count) => count + 1);
      }
    }
  }

  function handleFormSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void startPublish();
  }

  function handleRetryStatus(targetSlug: string) {
    cancelAsyncWork();
    const controller = new AbortController();
    activeRequestRef.current = controller;
    setPhase({
      kind: "publishing",
      slug: targetSlug,
      jobId: resolvedJobIdRef.current,
      pollProblem: null,
    });
    void resolveJobAndPoll(targetSlug, controller);
  }

  function handleTryAgainInline() {
    setFieldError(null);
    setBannerError(null);
    setPhase({ kind: "form" });
    setFocusTick((count) => count + 1);
  }

  async function handleCopyUrl(url: string) {
    setCopyStatus("idle");
    if (!navigator.clipboard?.writeText) {
      setCopyStatus("failed");
      return;
    }
    try {
      await navigator.clipboard.writeText(url);
      if (unmountedRef.current) return;
      setCopyStatus("copied");
      if (copyTimerRef.current !== null) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => {
        copyTimerRef.current = null;
        if (!unmountedRef.current) setCopyStatus("idle");
      }, 2_000);
    } catch {
      if (!unmountedRef.current) setCopyStatus("failed");
    }
  }

  const submitting = phase.kind === "submitting";

  return (
    <div className="publish-dialog__backdrop">
      <div
        ref={dialogRef}
        className="publish-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
      >
        <h2 id={titleId} className="publish-dialog__title">
          Publish your website
        </h2>

        {(phase.kind === "form" || phase.kind === "submitting") && (
          <form className="publish-dialog__form" noValidate onSubmit={handleFormSubmit}>
            {bannerError && (
              <div className="publish-dialog__banner">
                <ErrorBanner
                  message={bannerError.message}
                  {...(bannerError.requestId ? { requestId: bannerError.requestId } : {})}
                />
                {bannerError.canRetry && (
                  <div className="publish-dialog__inline-actions">
                    <Button variant="secondary" onClick={() => void startPublish()}>
                      Retry
                    </Button>
                  </div>
                )}
              </div>
            )}

            <TextInput
              label="Site address"
              name="slug"
              hint={`Lowercase letters, digits and hyphens, up to ${MAX_SLUG_LENGTH} characters.`}
              autoComplete="off"
              spellCheck={false}
              value={slug}
              disabled={submitting}
              onChange={(event) => {
                setSlug(event.currentTarget.value);
                if (fieldError) setFieldError(null);
                if (bannerError) setBannerError(null);
              }}
              {...(fieldError ? { error: fieldError } : {})}
            />

            <p className="publish-dialog__preview">
              Your site will be at{" "}
              <code className="publish-dialog__domain">{formatSitePreview(slug)}</code>
            </p>

            <div className="publish-dialog__actions">
              <Button variant="secondary" disabled={submitting} onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={submitting}>
                Publish
              </Button>
            </div>
          </form>
        )}

        {phase.kind === "publishing" && (
          <div className="publish-dialog__body">
            <p className="publish-dialog__status" role="status" aria-busy="true">
              <span className="publish-dialog__spinner" aria-hidden="true" />
              <span>Publishing...</span>
            </p>
            <p className="publish-dialog__preview">
              Publishing to{" "}
              <code className="publish-dialog__domain">{formatSitePreview(phase.slug)}</code>
            </p>
            {phase.pollProblem && (
              <ErrorBanner
                message={phase.pollProblem.message}
                {...(phase.pollProblem.requestId ? { requestId: phase.pollProblem.requestId } : {})}
              />
            )}
          </div>
        )}

        {phase.kind === "lookup-error" && (
          <div className="publish-dialog__body">
            <ErrorBanner
              message={phase.message}
              {...(phase.requestId ? { requestId: phase.requestId } : {})}
            />
            <div className="publish-dialog__actions">
              <Button variant="secondary" onClick={onClose}>
                Close
              </Button>
              {phase.canRetry && (
                <Button onClick={() => handleRetryStatus(phase.slug)}>Retry</Button>
              )}
            </div>
          </div>
        )}

        {phase.kind === "published" && (
          <div className="publish-dialog__body">
            <p className="publish-dialog__status publish-dialog__status--success" role="status">
              Your website is live!
            </p>
            <div className="publish-dialog__url-box">
              <a
                className="publish-dialog__url-link"
                href={phase.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                {phase.url}
              </a>
              <Button variant="secondary" onClick={() => void handleCopyUrl(phase.url)}>
                {copyStatus === "copied" ? "Copied" : "Copy"}
              </Button>
            </div>
            {copyStatus === "failed" && (
              <p className="form-field__error">Copy failed. Copy the link above manually.</p>
            )}
            <div className="publish-dialog__actions">
              <Button onClick={onClose}>Done</Button>
            </div>
          </div>
        )}

        {phase.kind === "failed" && (
          <div className="publish-dialog__body">
            <ErrorBanner
              message={phase.detail ? `${phase.message} ${phase.detail}` : phase.message}
            />
            <div className="publish-dialog__actions">
              <Button variant="secondary" onClick={onClose}>
                Close
              </Button>
              <Button onClick={handleTryAgainInline}>Try again</Button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
