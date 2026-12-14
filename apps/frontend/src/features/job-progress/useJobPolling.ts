import type { JobStatus, JobStatusResponse } from "@proofolio/contract-types";
import { useCallback, useEffect, useState } from "react";
import { isApiError, type ApiClient, type ApiError } from "../../api/index.ts";

/** Polling stops here. PUBLISHING is followed by the publish dialog (FE-31), not this page. */
export const STOP_STATUSES: ReadonlySet<JobStatus> = new Set([
  "PREVIEW_READY",
  "PUBLISHED",
  "FAILED",
]);

export const FAST_INTERVAL_MS = 3_000;
export const SLOW_INTERVAL_MS = 10_000;
export const BACKOFF_AFTER_MS = 60_000;

/** Every 3 seconds for the first minute, then every 10 seconds (FE-27). */
export function pollDelay(elapsedMs: number): number {
  return elapsedMs < BACKOFF_AFTER_MS ? FAST_INTERVAL_MS : SLOW_INTERVAL_MS;
}

export type JobPollState =
  /** No answer yet. `problem` is set when the last attempt failed and polling goes on. */
  | { kind: "loading"; problem: Error | null }
  | { kind: "job"; job: JobStatusResponse; problem: Error | null }
  /** 404 NOT_FOUND: no such job, or not this user's (HTTP API Contracts §5.3). Stopped. */
  | { kind: "not-found" }
  /** 401 or 403. The client already sent a 401 to /login. Stopped. */
  | { kind: "denied"; error: ApiError };

export interface JobPolling {
  state: JobPollState;
  /** Shows `job` (for example the body of a retry) and starts polling again from 3 seconds. */
  restart: (job?: JobStatusResponse) => void;
}

/**
 * Polls GET /api/jobs/{jobId} until the job reaches a status in STOP_STATUSES, the job is not
 * found or access is denied. Network errors and other failures are shown and polling goes on.
 * Stops, and aborts the request in flight, on unmount or when `jobId` changes.
 */
export function useJobPolling(jobId: string, client: Pick<ApiClient, "getJob">): JobPolling {
  const [state, setState] = useState<JobPollState>({ kind: "loading", problem: null });
  const [run, setRun] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const startedAt = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function poll() {
      try {
        const job = await client.getJob(jobId, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ kind: "job", job, problem: null });
        if (STOP_STATUSES.has(job.status)) return;
      } catch (error) {
        if (controller.signal.aborted) return;
        if (isApiError(error) && error.status === 404) {
          setState({ kind: "not-found" });
          return;
        }
        if (isApiError(error) && (error.status === 401 || error.status === 403)) {
          setState({ kind: "denied", error });
          return;
        }
        const problem = error instanceof Error ? error : new Error(String(error));
        setState((current) =>
          current.kind === "job" || current.kind === "loading" ? { ...current, problem } : current,
        );
      }
      timer = setTimeout(() => void poll(), pollDelay(Date.now() - startedAt));
    }

    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [jobId, client, run]);

  const restart = useCallback((job?: JobStatusResponse) => {
    if (job) setState({ kind: "job", job, problem: null });
    setRun((value) => value + 1);
  }, []);

  return { state, restart };
}
