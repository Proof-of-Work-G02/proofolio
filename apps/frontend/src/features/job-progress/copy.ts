import type {
  JobError,
  JobStatus,
  JobTask,
  JobWarning,
  SourceType,
} from "@proofolio/contract-types";
import type { StepStatus } from "../../components/Stepper.tsx";

/**
 * User-facing text for the job progress screen (FE-27). Failures and warnings are described
 * from their codes, stage and source; the server's `message` text is never shown as is.
 */

export const SOURCE_LABELS: Record<SourceType, string> = {
  CV: "CV",
  GITHUB: "GitHub",
  LINKEDIN: "LinkedIn",
};

const SOURCE_ORDER: SourceType[] = ["CV", "GITHUB", "LINKEDIN"];

/** One line for each job status (HTTP API Contracts §3.2, Failure Handling Design §6.1). */
export const STATUS_TEXT: Record<JobStatus, string> = {
  QUEUED: "Waiting to start…",
  PROCESSING: "Reading your sources…",
  AGGREGATING: "Combining what we found…",
  GENERATING: "Generating your website…",
  PREVIEW_READY: "Your preview is ready.",
  PUBLISHING: "Publishing your website…",
  PUBLISHED: "Your website is live.",
  FAILED: "We couldn't build your website.",
};

const TASK_TEXT: Record<JobTask["status"], string> = {
  PENDING: "in progress",
  COMPLETED: "imported",
  FAILED: "not imported",
};

export interface SourceStep {
  label: string;
  status: StepStatus;
}

/** The tasks of a job, CV first, as Stepper steps. Only the requested sources are listed. */
export function sourceSteps(tasks: readonly JobTask[], jobStatus: JobStatus): SourceStep[] {
  return [...tasks]
    .sort((a, b) => SOURCE_ORDER.indexOf(a.sourceType) - SOURCE_ORDER.indexOf(b.sourceType))
    .map((task) => ({
      label: `${SOURCE_LABELS[task.sourceType]} (${
        task.status === "PENDING" && jobStatus === "QUEUED" ? "waiting" : TASK_TEXT[task.status]
      })`,
      status: stepStatus(task.status, jobStatus),
    }));
}

function stepStatus(task: JobTask["status"], job: JobStatus): StepStatus {
  if (task === "COMPLETED") return "done";
  if (task === "FAILED") return "failed";
  return job === "QUEUED" || job === "FAILED" ? "pending" : "active";
}

/** A skipped optional source (Failure Handling Design §6.5). */
export function warningText(warning: JobWarning): string {
  const source = SOURCE_LABELS[warning.sourceType];
  const what = warning.sourceType === "GITHUB" ? "GitHub profile" : "LinkedIn PDF";
  switch (warning.errorCode) {
    case "SOURCE_NOT_FOUND":
      return `We couldn't find that ${what}. Your site is built without it.`;
    case "SOURCE_UNREADABLE":
      return `We couldn't read your ${what}. Your site is built without it.`;
    case "SOURCE_EMPTY":
      return `Your ${what} had nothing we could use. Your site is built without it.`;
    default:
      return `${source} could not be imported. Your site is built without it.`;
  }
}

/** Headline and next step for a FAILED job, from `error { code, stage, retryable }`. */
export function failureText(error: JobError | undefined): { title: string; detail: string } {
  const title = (() => {
    switch (error?.stage) {
      case "CV_EXTRACTION":
        if (error.code === "SOURCE_UNREADABLE") return "We couldn't read your CV.";
        if (error.code === "SOURCE_EMPTY") return "We couldn't find anything to use in your CV.";
        return "We couldn't process your CV.";
      case "GITHUB_ANALYSIS":
        return "We couldn't import your GitHub profile.";
      case "LINKEDIN_EXTRACTION":
        return "We couldn't import your LinkedIn PDF.";
      case "WEBSITE_GENERATION":
        return "We couldn't generate your website.";
      case "WEBSITE_PUBLISHING":
        return "We couldn't publish your website.";
      default:
        return STATUS_TEXT.FAILED;
    }
  })();
  const cause =
    error?.code === "TIMEOUT"
      ? "It took longer than it should."
      : error?.retryable
        ? "This looks like a temporary problem."
        : "";
  const next = error?.retryable
    ? "You can try again."
    : "Please start over, for example with a different file.";
  return { title, detail: cause ? `${cause} ${next}` : next };
}
