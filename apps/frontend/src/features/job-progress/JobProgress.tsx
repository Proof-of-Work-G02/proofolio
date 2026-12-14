import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api, isApiError, type ApiClient } from "../../api/index.ts";
import { Button } from "../../components/Button.tsx";
import { ErrorBanner } from "../../components/ErrorBanner.tsx";
import { Stepper } from "../../components/Stepper.tsx";
import { failureText, sourceSteps, STATUS_TEXT, warningText } from "./copy.ts";
import { useJobPolling } from "./useJobPolling.ts";
import "./JobProgress.css";

export interface JobProgressProps {
  jobId: string;
  /** Only for tests and stories. Defaults to the app's Core Backend client. */
  client?: Pick<ApiClient, "getJob" | "retryJob">;
}

const POLL_PROBLEM = "We're having trouble getting the latest progress. We'll keep trying.";

/**
 * Progress of one job (FE-27): polls GET /api/jobs/{jobId} (HTTP API Contracts §3.2), shows each
 * requested source, skipped optional sources from `warnings`, a link to the preview once the
 * website exists, and on FAILED a Retry (POST /api/jobs/{jobId}/retry, §3.5) when the failure
 * is retryable or Start over when it is not.
 */
export function JobProgress({ jobId, client = api }: JobProgressProps) {
  const { state, restart } = useJobPolling(jobId, client);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<Error | null>(null);
  const retryRequest = useRef<AbortController | null>(null);

  useEffect(() => () => retryRequest.current?.abort(), []);

  async function retry() {
    retryRequest.current?.abort();
    const controller = new AbortController();
    retryRequest.current = controller;
    setRetrying(true);
    setRetryError(null);
    try {
      const job = await client.retryJob(jobId, { signal: controller.signal });
      restart(job);
    } catch (error) {
      if (controller.signal.aborted) return;
      setRetryError(error instanceof Error ? error : new Error(String(error)));
      // 409 JOB_NOT_RETRYABLE: the job moved on (or can't be retried); show where it is now.
      if (isApiError(error, "JOB_NOT_RETRYABLE")) restart();
    } finally {
      if (!controller.signal.aborted) setRetrying(false);
    }
  }

  if (state.kind === "not-found") {
    return (
      <section className="job-progress">
        <ErrorBanner message="We couldn't find this job. Check the link, or start a new website." />
        <div className="job-progress__actions">
          <Link className="button button--secondary" to="/new">
            Start a new website
          </Link>
        </div>
      </section>
    );
  }

  if (state.kind === "denied") {
    return (
      <section className="job-progress">
        <ErrorBanner
          message="You don't have access to this job."
          {...(state.error.requestId ? { requestId: state.error.requestId } : {})}
        />
      </section>
    );
  }

  const problem = state.problem;
  const problemBanner = problem && (
    <ErrorBanner
      message={POLL_PROBLEM}
      {...(isApiError(problem) && problem.requestId ? { requestId: problem.requestId } : {})}
    />
  );

  if (state.kind === "loading") {
    return (
      <section className="job-progress">
        <p role="status">Loading progress…</p>
        {problemBanner}
      </section>
    );
  }

  const { job } = state;
  const failed = job.status === "FAILED";
  const failure = failed ? failureText(job.error) : null;
  const working = !failed && job.status !== "PREVIEW_READY" && job.status !== "PUBLISHED";

  return (
    <section className="job-progress">
      <p className="job-progress__status" role="status" aria-busy={working || undefined}>
        {working && <span className="job-progress__spinner" aria-hidden="true" />}
        {STATUS_TEXT[job.status]}
      </p>

      <Stepper steps={sourceSteps(job.tasks, job.status)} label="Your sources" />

      {job.warnings.length > 0 && (
        <ul className="job-progress__warnings" aria-label="Skipped sources">
          {job.warnings.map((warning) => (
            <li className="job-progress__warning" key={warning.sourceType}>
              {warningText(warning)}
            </li>
          ))}
        </ul>
      )}

      {problemBanner}

      {failure && (
        <div className="job-progress__failure">
          <ErrorBanner message={`${failure.title} ${failure.detail}`} />
          <p className="job-progress__reference">
            If you contact support, mention job <code>{job.jobId}</code>.
          </p>
        </div>
      )}

      {retryError && (
        <ErrorBanner
          message={
            isApiError(retryError, "JOB_NOT_RETRYABLE")
              ? "This job can't be retried any more."
              : "We couldn't start the retry. Please try again."
          }
          {...(isApiError(retryError) && retryError.requestId
            ? { requestId: retryError.requestId }
            : {})}
        />
      )}

      <div className="job-progress__actions">
        {job.websiteId !== undefined && (
          <Link
            className="button button--primary"
            to={`/websites/${encodeURIComponent(job.websiteId)}/preview`}
            state={{ jobId: job.jobId }}
          >
            Open preview
          </Link>
        )}
        {job.status === "PUBLISHED" && job.url !== undefined && (
          <a className="button button--secondary" href={job.url}>
            Visit your website
          </a>
        )}
        {failed && job.error?.retryable === true && (
          <Button loading={retrying} onClick={() => void retry()}>
            Retry
          </Button>
        )}
        {failed && job.error?.retryable !== true && (
          <Link className="button button--secondary" to="/new">
            Start over
          </Link>
        )}
      </div>
    </section>
  );
}
