/**
 * Upload limits of the source submission form (FE-26). Change them here only.
 *
 * They mirror the Core Backend defaults (services/core-backend: `upload_max_bytes` is 10 MiB per
 * file; the CV may be PDF or DOCX, the LinkedIn export only PDF). The server is the authority:
 * these checks only save the user a failed upload.
 */

/** Largest file the form accepts, per file. */
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

/** MAX_UPLOAD_BYTES for people: "10 MB". */
export const MAX_UPLOAD_LABEL = `${MAX_UPLOAD_BYTES / (1024 * 1024)} MB`;

export interface FileRule {
  /** File name endings, lower case, with the dot. */
  extensions: readonly string[];
  /** MIME types. */
  mimeTypes: readonly string[];
  /** For messages, for example "PDF or DOCX". */
  label: string;
}

export const PDF_MIME = "application/pdf";
export const DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export const CV_RULE: FileRule = {
  extensions: [".pdf", ".docx"],
  mimeTypes: [PDF_MIME, DOCX_MIME],
  label: "PDF or DOCX",
};

export const LINKEDIN_RULE: FileRule = {
  extensions: [".pdf"],
  mimeTypes: [PDF_MIME],
  label: "PDF",
};

/** Value for an <input type="file"> `accept` attribute. */
export function acceptAttribute(rule: FileRule): string {
  return [...rule.extensions, ...rule.mimeTypes].join(",");
}
