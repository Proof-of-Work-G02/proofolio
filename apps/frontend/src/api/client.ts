import type {
  CreateJobResponse,
  JobStatusResponse,
  PublishRequest,
  PublishResponse,
  SectionUpdateRequest,
  TemplateListResponse,
  WebsiteListResponse,
  WebsitePreview,
  WebsiteUnpublishResponse,
} from "@proofolio/contract-types";
import type { CsrfTokenSource } from "./csrf.ts";
import { ApiError, NetworkError, toApiError } from "./errors.ts";

/**
 * Typed client for the Core Backend public API (contracts/openapi/core-api.yaml,
 * HTTP API Contracts §3, Template System Spec §7). Every method maps to one operationId.
 *
 * - Requests send the `pf_session` cookie (`credentials: "include"`), because the app and the
 *   backend are on different origins in development.
 * - POST and PUT requests send `X-CSRF-Token` from the CsrfTokenSource.
 * - A non-2xx answer throws ApiError; no answer at all throws NetworkError. An aborted request
 *   rejects with the AbortSignal's reason, unchanged.
 * - Nothing is retried automatically. POST /api/jobs must never be (Communication Standards
 *   §6.5); job status is polled by the caller anyway.
 */
export interface ApiClient {
  /** POST /api/jobs (createJob). 202: accepted, not finished. */
  createJob(input: CreateJobInput, options?: RequestOptions): Promise<CreateJobResponse>;
  /** GET /api/jobs/{jobId} (getJob). Poll this. */
  getJob(jobId: string, options?: RequestOptions): Promise<JobStatusResponse>;
  /** POST /api/jobs/{jobId}/retry (retryJob). 409 JOB_NOT_RETRYABLE when it can't be retried. */
  retryJob(jobId: string, options?: RequestOptions): Promise<JobStatusResponse>;
  /** GET /api/templates (listTemplates). */
  listTemplates(options?: RequestOptions): Promise<TemplateListResponse>;
  /** GET /api/websites (listWebsites). My sites, newest first. */
  listWebsites(options?: RequestOptions): Promise<WebsiteListResponse>;
  /** GET /api/websites/{websiteId}/preview (getWebsitePreview). 409 NOT_READY before the draft. */
  getWebsitePreview(websiteId: string, options?: RequestOptions): Promise<WebsitePreview>;
  /**
   * POST /api/websites/{websiteId}/publish (publishWebsite). Resolves with status PUBLISHING
   * (202) or PUBLISHED (200, repeat after success). Poll getJob for the outcome.
   */
  publishWebsite(
    websiteId: string,
    body: PublishRequest,
    options?: RequestOptions,
  ): Promise<PublishResponse>;
  /**
   * PUT /api/websites/{websiteId}/sections/{sectionId} (updateWebsiteSection). Replaces one
   * section's data in the draft and resolves with the updated preview. 409 NOT_READY when the
   * draft can't be edited right now, 422 VALIDATION_ERROR (with `details`) when the data is
   * not valid for that section.
   */
  updateWebsiteSection(
    websiteId: string,
    sectionId: string,
    body: SectionUpdateRequest,
    options?: RequestOptions,
  ): Promise<WebsitePreview>;
  /**
   * POST /api/websites/{websiteId}/unpublish (unpublishWebsite). Takes a published site
   * offline; it becomes a draft again and keeps its slug. 409 NOT_READY when not published.
   */
  unpublishWebsite(websiteId: string, options?: RequestOptions): Promise<WebsiteUnpublishResponse>;
  /** DELETE /api/websites/{websiteId} (deleteWebsite). 409 NOT_READY while it is being built. */
  deleteWebsite(websiteId: string, options?: RequestOptions): Promise<void>;
}

/** Multipart fields of POST /api/jobs. */
export interface CreateJobInput {
  /** The CV (PDF or DOCX). */
  cv: Blob;
  /** Template id from listTemplates(). */
  templateId: string;
  /** GitHub username or profile URL; the server normalizes it. */
  githubUsername?: string;
  /** LinkedIn profile export (PDF). */
  linkedinPdf?: Blob;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

export interface ApiClientOptions {
  /** Base URL including /api, for example http://localhost:8000/api (config.apiBaseUrl). */
  baseUrl: string;
  csrf: CsrfTokenSource;
  /** Defaults to the global fetch, looked up on every call so test interceptors apply. */
  fetch?: typeof fetch;
  /**
   * Called when an /api call answers 401 (no or expired session), before the ApiError is
   * thrown. The app uses it to send the user to /login. Not called for a 401 from the CSRF
   * token fetch (GET /auth/me), which only means "not signed in yet".
   */
  onUnauthenticated?: (error: ApiError) => void;
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

interface SendOptions extends RequestOptions {
  body?: FormData | object;
}

export function createApiClient(options: ApiClientOptions): ApiClient {
  const { baseUrl, csrf } = options;
  const doFetch = options.fetch ?? ((input, init) => globalThis.fetch(input, init));

  async function send<T>(method: Method, path: `/${string}`, opts: SendOptions = {}): Promise<T> {
    const headers = new Headers({ Accept: "application/json" });
    let body: BodyInit | undefined;
    if (opts.body instanceof FormData) {
      // Let fetch set multipart/form-data with its boundary.
      body = opts.body;
    } else if (opts.body !== undefined) {
      headers.set("Content-Type", "application/json");
      body = JSON.stringify(opts.body);
    }
    if (method !== "GET") {
      headers.set("X-CSRF-Token", await csrf.getToken());
    }
    opts.signal?.throwIfAborted();

    let response: Response;
    try {
      response = await doFetch(`${baseUrl}${path}`, {
        method,
        headers,
        credentials: "include",
        ...(body === undefined ? {} : { body }),
        ...(opts.signal === undefined ? {} : { signal: opts.signal }),
      });
    } catch (error) {
      if (opts.signal?.aborted) throw opts.signal.reason;
      throw new NetworkError(error);
    }

    if (!response.ok) {
      const error = await toApiError(response);
      // The session's token changed (or was never valid): fetch a fresh one next time.
      if (error.code === "CSRF_INVALID") csrf.invalidate();
      if (response.status === 401) options.onUnauthenticated?.(error);
      throw error;
    }
    if (response.status === 204) return undefined as T;
    try {
      return (await response.json()) as T;
    } catch {
      throw new ApiError({
        status: response.status,
        code: null,
        message: "The server sent a response that could not be read.",
        requestId: response.headers.get("X-Request-Id"),
      });
    }
  }

  const id = (value: string) => {
    if (value === "") throw new TypeError("An id must not be empty.");
    return encodeURIComponent(value);
  };

  return {
    createJob(input, opts) {
      const form = new FormData();
      form.append("cv", input.cv);
      form.append("templateId", input.templateId);
      if (input.githubUsername !== undefined && input.githubUsername.trim() !== "") {
        form.append("githubUsername", input.githubUsername.trim());
      }
      if (input.linkedinPdf !== undefined) form.append("linkedinPdf", input.linkedinPdf);
      return send("POST", "/jobs", { ...opts, body: form });
    },
    getJob(jobId, opts) {
      return send("GET", `/jobs/${id(jobId)}`, opts);
    },
    retryJob(jobId, opts) {
      return send("POST", `/jobs/${id(jobId)}/retry`, opts);
    },
    listTemplates(opts) {
      return send("GET", "/templates", opts);
    },
    listWebsites(opts) {
      return send("GET", "/websites", opts);
    },
    getWebsitePreview(websiteId, opts) {
      return send("GET", `/websites/${id(websiteId)}/preview`, opts);
    },
    publishWebsite(websiteId, body, opts) {
      return send("POST", `/websites/${id(websiteId)}/publish`, { ...opts, body });
    },
    updateWebsiteSection(websiteId, sectionId, body, opts) {
      return send("PUT", `/websites/${id(websiteId)}/sections/${id(sectionId)}`, {
        ...opts,
        body,
      });
    },
    unpublishWebsite(websiteId, opts) {
      return send("POST", `/websites/${id(websiteId)}/unpublish`, opts);
    },
    deleteWebsite(websiteId, opts) {
      return send("DELETE", `/websites/${id(websiteId)}`, opts);
    },
  };
}
