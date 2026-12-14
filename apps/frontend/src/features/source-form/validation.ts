import { isApiError, NetworkError } from "../../api/index.ts";
import {
  CV_RULE,
  LINKEDIN_RULE,
  MAX_UPLOAD_BYTES,
  MAX_UPLOAD_LABEL,
  type FileRule,
} from "./limits.ts";

/** The multipart fields of POST /api/jobs (contracts/openapi/core-api.yaml, createJob). */
export type SourceField = "cv" | "githubUsername" | "linkedinPdf" | "templateId";

/** The form's own field for the LinkedIn consent checkbox. It is not sent to the server. */
export type FormField = SourceField | "linkedinConsent";

export type FieldErrors = Partial<Record<FormField, string>>;

export interface SourceFormValues {
  cv: File | null;
  githubUsername: string;
  linkedinPdf: File | null;
  linkedinConsent: boolean;
  templateId: string | null;
}

/** An error that belongs to the whole form, shown in an ErrorBanner. */
export interface FormError {
  message: string;
  requestId: string | null;
}

const SOURCE_FIELDS: readonly SourceField[] = ["cv", "githubUsername", "linkedinPdf", "templateId"];

/**
 * A GitHub username: letters, digits and single hyphens, not at the start or end, at most 39
 * characters. Same pattern as the Core Backend (ingestion.py, GITHUB_USERNAME).
 */
const GITHUB_USERNAME = /^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/;

/** github.com/<name>, with an optional scheme, www. and trailing slash. */
const GITHUB_PROFILE_URL = /^(?:https?:\/\/)?(?:www\.)?github\.com\/([^/?#\s]+)\/?$/i;

/**
 * Turns what the user typed into a GitHub username.
 *
 * Accepts `octocat`, `https://github.com/octocat` (also `http://`, `www.` and without a scheme)
 * and a trailing slash. Returns `""` for an empty value and `null` for something that is not a
 * GitHub username or profile URL.
 */
export function normalizeGithubUsername(value: string): string | null {
  const trimmed = value.trim();
  if (trimmed === "") return "";
  const fromUrl = GITHUB_PROFILE_URL.exec(trimmed)?.[1];
  const candidate = fromUrl ?? trimmed;
  return GITHUB_USERNAME.test(candidate) ? candidate : null;
}

function matchesRule(file: File, rule: FileRule): boolean {
  const name = file.name.toLowerCase();
  if (rule.extensions.some((extension) => name.endsWith(extension))) return true;
  // Some systems give files without a usual ending; fall back to the browser's MIME type.
  return file.type !== "" && rule.mimeTypes.includes(file.type);
}

/** Checks one file against a rule. Returns the message to show, or undefined when it is fine. */
export function validateFile(file: File, rule: FileRule): string | undefined {
  if (!matchesRule(file, rule)) return `Upload a ${rule.label} file.`;
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_UPLOAD_BYTES)
    return `This file is too large. The limit is ${MAX_UPLOAD_LABEL}.`;
  return undefined;
}

export function validateCv(file: File | null): string | undefined {
  return file === null ? "Add your CV." : validateFile(file, CV_RULE);
}

export function validateLinkedinPdf(file: File | null): string | undefined {
  return file === null ? undefined : validateFile(file, LINKEDIN_RULE);
}

export function validateGithubUsername(value: string): string | undefined {
  return normalizeGithubUsername(value) === null
    ? "Enter a GitHub username or a link like https://github.com/your-name."
    : undefined;
}

/** Client-side checks before submit. Empty object when the form can be sent. */
export function validateSourceForm(values: SourceFormValues): FieldErrors {
  const errors: FieldErrors = {};
  const cv = validateCv(values.cv);
  if (cv) errors.cv = cv;
  const github = validateGithubUsername(values.githubUsername);
  if (github) errors.githubUsername = github;
  const linkedin = validateLinkedinPdf(values.linkedinPdf);
  if (linkedin) errors.linkedinPdf = linkedin;
  if (values.linkedinPdf !== null && !values.linkedinConsent) {
    errors.linkedinConsent = "Confirm that we may process your LinkedIn PDF, or remove it.";
  }
  if (values.templateId === null) errors.templateId = "Pick a template.";
  return errors;
}

export interface SubmitErrors {
  fields: FieldErrors;
  form: FormError | null;
}

function isSourceField(value: string): value is SourceField {
  return (SOURCE_FIELDS as readonly string[]).includes(value);
}

/** The file fields that were sent, for an error the server does not tie to a field. */
function sentFiles(values: SourceFormValues): ("cv" | "linkedinPdf")[] {
  const files: ("cv" | "linkedinPdf")[] = [];
  if (values.cv) files.push("cv");
  if (values.linkedinPdf) files.push("linkedinPdf");
  return files;
}

/**
 * Maps a failed createJob to messages on the form (HTTP API Contracts §6, core-api.yaml).
 *
 * - 413 FILE_TOO_LARGE and 415 UNSUPPORTED_FILE_TYPE carry no field, so the message goes on the
 *   file that caused it when only one file was sent (or only one is over the limit), and on both
 *   file fields otherwise.
 * - 422 VALIDATION_ERROR puts each `details` entry on its field. Entries for other fields, or a
 *   422 without details, go in the banner.
 * - Anything else (400, 403, 429, 500, 503, no connection) goes in the banner with the request id.
 */
export function mapSubmitError(error: unknown, values: SourceFormValues): SubmitErrors {
  if (isApiError(error, "FILE_TOO_LARGE") || (isApiError(error) && error.status === 413)) {
    const files = sentFiles(values);
    const oversized = files.filter((field) => (values[field]?.size ?? 0) > MAX_UPLOAD_BYTES);
    const targets = oversized.length > 0 ? oversized : files;
    const message =
      targets.length === 1
        ? `This file is too large. The limit is ${MAX_UPLOAD_LABEL}.`
        : `One of your files is too large. Each file can be at most ${MAX_UPLOAD_LABEL}.`;
    return { fields: Object.fromEntries(targets.map((field) => [field, message])), form: null };
  }

  if (isApiError(error, "UNSUPPORTED_FILE_TYPE") || (isApiError(error) && error.status === 415)) {
    const targets = sentFiles(values);
    if (targets.length === 1) {
      const rule = targets[0] === "cv" ? CV_RULE : LINKEDIN_RULE;
      return {
        fields: { [targets[0] as string]: `We could not read this file as a ${rule.label}.` },
        form: null,
      };
    }
    const message = `We could not read one of your files. Your CV must be a ${CV_RULE.label} and your LinkedIn export a ${LINKEDIN_RULE.label}.`;
    return { fields: Object.fromEntries(targets.map((field) => [field, message])), form: null };
  }

  if (isApiError(error, "VALIDATION_ERROR")) {
    const fields: FieldErrors = {};
    const other: string[] = [];
    for (const detail of error.details) {
      if (isSourceField(detail.field)) {
        fields[detail.field] ??= detail.message;
      } else {
        other.push(detail.message);
      }
    }
    const hasFieldErrors = Object.keys(fields).length > 0;
    const form =
      other.length > 0 || !hasFieldErrors
        ? { message: [error.message, ...other].join(" "), requestId: error.requestId }
        : null;
    return { fields, form };
  }

  if (isApiError(error)) {
    const wait =
      error.retryAfterSeconds !== null ? ` Try again in ${error.retryAfterSeconds} seconds.` : "";
    return { fields: {}, form: { message: error.message + wait, requestId: error.requestId } };
  }
  if (error instanceof NetworkError) {
    return { fields: {}, form: { message: error.message, requestId: null } };
  }
  return {
    fields: {},
    form: { message: "Something went wrong. Please try again.", requestId: null },
  };
}
