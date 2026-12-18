/**
 * MSW request handlers for the Core Backend public API (contracts/openapi/core-api.yaml).
 * `handlers` answer the happy path with the contract examples. `scenarioHandlers` holds one
 * named error case per contract status; put it in front of `handlers` to trigger it:
 * `server.use(...scenarioHandlers["slug-taken"])` in a test, or `?mock=slug-taken` in
 * `npm run dev:mock` (see browser.ts).
 *
 * Used by tests (msw/node, src/test/mockServer.ts) and by the dev:mock browser worker.
 */
import type {
  ErrorCode,
  ErrorResponse,
  JobStatusResponse,
  WebsitePreview,
} from "@proofolio/contract-types";
import { http, HttpResponse, type HttpHandler } from "msw";
import { config } from "../../config.ts";
import { fixtures, MOCK_CSRF_TOKEN } from "./fixtures.ts";

const api = config.apiBaseUrl;

let requestCounter = 0;
type MockAuthState = "default" | "authenticated" | "unauthenticated";
let mockAuthState: MockAuthState = "default";

function authMeResponse() {
  if (mockAuthState === "unauthenticated") {
    return errorResponse(401, "UNAUTHENTICATED", "Please sign in.");
  }
  return HttpResponse.json({
    user: mockAuthState === "authenticated" ? { name: "Local Test User" } : {},
    csrfToken: MOCK_CSRF_TOKEN,
  });
}

function unauthenticatedAuthMeResponse() {
  if (mockAuthState === "authenticated") return authMeResponse();
  return errorResponse(401, "UNAUTHENTICATED", "Please sign in again.");
}

export function resetMockAuthState(): void {
  mockAuthState = "default";
}

/** GET /api/jobs/{jobId} calls seen by the job-progress and job-failed scenarios. */
let jobPolls = 0;
let jobRetried = false;
let pendingPublish: { slug: string; polls: number } | null = null;
let publishShouldFail = false;
let slugTakenUsed = false;
/** Section edits made through PUT /api/websites/{id}/sections/{sectionId}, so reloads show them. */
const sectionEdits = new Map<string, Record<string, unknown>>();

function previewWithEdits(websiteId: string): WebsitePreview {
  const preview = fixtures.websitePreview;
  return {
    ...preview,
    websiteId,
    content: {
      sections: preview.content.sections.map((section) => {
        const edited = sectionEdits.get(`${websiteId}/${section.id}`);
        return edited ? { ...section, data: edited } : section;
      }),
    } as WebsitePreview["content"],
  };
}

export function resetMockJobState(): void {
  sectionEdits.clear();
  jobPolls = 0;
  jobRetried = false;
  pendingPublish = null;
  publishShouldFail = false;
  slugTakenUsed = false;
}

function nextPublishJob(jobId: string): JobStatusResponse {
  const pending = pendingPublish;
  if (pending === null) {
    return { ...fixtures.jobStatusResponse, jobId };
  }
  if (pending.polls === 0) {
    pending.polls += 1;
    return {
      jobId,
      status: "PUBLISHING",
      tasks: fixtures.jobStatusResponse.tasks,
      warnings: [],
      websiteId: "website-456",
    };
  }
  if (publishShouldFail) {
    pendingPublish = null;
    return {
      jobId,
      status: "PREVIEW_READY",
      tasks: fixtures.jobStatusResponse.tasks,
      warnings: [],
      websiteId: "website-456",
      error: {
        code: "PUBLISH_ASSET_ERROR",
        message: "We couldn't upload your website files.",
        stage: "WEBSITE_PUBLISHING",
        retryable: true,
      },
    };
  }
  return {
    ...fixtures.jobStatusResponse,
    jobId,
    status: "PUBLISHED",
    slug: pending.slug,
    url: `https://${pending.slug}.ourdomain.com`,
  };
}

/**
 * The job a CV + GitHub + LinkedIn submission goes through, one entry per poll; the last entry
 * repeats. LinkedIn is skipped with a warning (Failure Handling Design §6.5).
 */
function jobSequence(jobId: string): JobStatusResponse[] {
  const task = (
    sourceType: "CV" | "GITHUB" | "LINKEDIN",
    status: "PENDING" | "COMPLETED" | "FAILED",
  ) => ({
    taskId: `task-${sourceType.toLowerCase()}`,
    sourceType,
    status,
  });
  const linkedinWarning = {
    sourceType: "LINKEDIN" as const,
    errorCode: "SOURCE_UNREADABLE" as const,
    message: "The LinkedIn PDF could not be read. Your site was built from your CV.",
  };
  const base = { jobId, warnings: [] };
  return [
    {
      ...base,
      status: "QUEUED",
      tasks: [task("CV", "PENDING"), task("GITHUB", "PENDING"), task("LINKEDIN", "PENDING")],
    },
    {
      ...base,
      status: "PROCESSING",
      tasks: [task("CV", "PENDING"), task("GITHUB", "PENDING"), task("LINKEDIN", "PENDING")],
    },
    {
      ...base,
      status: "PROCESSING",
      tasks: [task("CV", "COMPLETED"), task("GITHUB", "PENDING"), task("LINKEDIN", "FAILED")],
      warnings: [linkedinWarning],
    },
    {
      ...base,
      status: "AGGREGATING",
      tasks: [task("CV", "COMPLETED"), task("GITHUB", "COMPLETED"), task("LINKEDIN", "FAILED")],
      warnings: [linkedinWarning],
    },
    {
      ...base,
      status: "GENERATING",
      tasks: [task("CV", "COMPLETED"), task("GITHUB", "COMPLETED"), task("LINKEDIN", "FAILED")],
      warnings: [linkedinWarning],
    },
    {
      ...base,
      status: "PREVIEW_READY",
      tasks: [task("CV", "COMPLETED"), task("GITHUB", "COMPLETED"), task("LINKEDIN", "FAILED")],
      warnings: [linkedinWarning],
      websiteId: "website-456",
    },
  ];
}

function nextInSequence(jobId: string): JobStatusResponse {
  const sequence = jobSequence(jobId);
  const job = sequence[Math.min(jobPolls, sequence.length - 1)] as JobStatusResponse;
  jobPolls += 1;
  return job;
}

function failedJob(jobId: string): JobStatusResponse {
  return {
    jobId,
    status: "FAILED",
    tasks: [{ taskId: "task-cv", sourceType: "CV", status: "FAILED" }],
    warnings: [],
    error: {
      code: "STORAGE_ERROR",
      message: "We could not process your CV. Please try again.",
      stage: "CV_EXTRACTION",
      retryable: true,
    },
  };
}

function mockTestLoginResponse() {
  mockAuthState = "authenticated";
  return HttpResponse.json({ userId: "local-test-user" });
}

/** A contract ErrorResponse with a matching X-Request-Id header. */
export function errorResponse(
  status: number,
  code: ErrorCode,
  message: string,
  extra: { details?: NonNullable<ErrorResponse["error"]["details"]>; headers?: HeadersInit } = {},
) {
  requestCounter += 1;
  const requestId = `req-mock-${requestCounter}`;
  const body: ErrorResponse = {
    error: { code, message, requestId, ...(extra.details ? { details: extra.details } : {}) },
  };
  const headers = new Headers(extra.headers);
  headers.set("X-Request-Id", requestId);
  return HttpResponse.json(body, { status, headers });
}

function csrfRejected(request: Request) {
  return request.headers.get("X-CSRF-Token") === MOCK_CSRF_TOKEN
    ? null
    : errorResponse(403, "CSRF_INVALID", "Your session expired. Reload the page and try again.");
}

export const handlers = [
  http.get(`${config.apiOrigin}/auth/me`, () => authMeResponse()),

  http.post(`${config.apiOrigin}/auth/logout`, ({ request }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    mockAuthState = "unauthenticated";
    return new HttpResponse(null, { status: 204 });
  }),

  http.post(`${config.apiOrigin}/auth/test-login`, () => mockTestLoginResponse()),

  http.post(`${api}/jobs`, async ({ request }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    const form = await request.formData();
    const details: { field: string; message: string }[] = [];
    const cv = form.get("cv");
    if (cv === null || typeof cv === "string")
      details.push({ field: "cv", message: "Add your CV." });
    if (!form.get("templateId")) details.push({ field: "templateId", message: "Pick a template." });
    const [first, ...rest] = details;
    if (first) {
      return errorResponse(422, "VALIDATION_ERROR", "Some fields need attention.", {
        details: [first, ...rest],
      });
    }
    jobPolls = 0;
    pendingPublish = null;
    publishShouldFail = false;
    return HttpResponse.json(fixtures.createJobResponse, { status: 202 });
  }),

  http.get(`${api}/jobs/:jobId`, ({ params }) => {
    const jobId = String(params.jobId);
    if (pendingPublish !== null) {
      return HttpResponse.json(nextPublishJob(jobId));
    }
    return HttpResponse.json({ ...fixtures.jobStatusResponse, jobId });
  }),

  http.post(`${api}/jobs/:jobId/retry`, ({ request }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    return errorResponse(409, "JOB_NOT_RETRYABLE", "This job can't be retried.");
  }),

  http.get(`${api}/templates`, () => HttpResponse.json(fixtures.templateListResponse)),

  http.get(`${api}/websites`, () => HttpResponse.json(fixtures.websiteListResponse)),

  http.get(`${api}/websites/:websiteId/preview`, ({ params }) =>
    HttpResponse.json(previewWithEdits(String(params.websiteId))),
  ),

  http.post(`${api}/websites/:websiteId/unpublish`, ({ request, params }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    return HttpResponse.json({
      websiteId: String(params.websiteId),
      slug: "alex-popescu",
      status: "PREVIEW_READY",
    });
  }),

  http.delete(`${api}/websites/:websiteId`, ({ request }) => {
    return csrfRejected(request) ?? new HttpResponse(null, { status: 204 });
  }),

  http.put(`${api}/websites/:websiteId/sections/:sectionId`, async ({ request, params }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    const websiteId = String(params.websiteId);
    const sectionId = String(params.sectionId);
    if (!fixtures.websitePreview.content.sections.some((section) => section.id === sectionId)) {
      return errorResponse(404, "NOT_FOUND", "Not found.");
    }
    const body = (await request.json()) as { data?: unknown };
    if (typeof body.data !== "object" || body.data === null || Array.isArray(body.data)) {
      return errorResponse(422, "VALIDATION_ERROR", "Invalid request fields.");
    }
    sectionEdits.set(`${websiteId}/${sectionId}`, body.data as Record<string, unknown>);
    return HttpResponse.json(previewWithEdits(websiteId));
  }),

  http.post(`${api}/websites/:websiteId/publish`, async ({ request, params }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    const body = (await request.json()) as { slug?: unknown };
    if (typeof body.slug !== "string" || body.slug === "") {
      return errorResponse(422, "VALIDATION_ERROR", "Choose an address for your site.", {
        details: [{ field: "slug", message: "Required." }],
      });
    }
    pendingPublish = { slug: body.slug, polls: 0 };
    publishShouldFail = false;
    return HttpResponse.json(
      { ...fixtures.publishResponse, websiteId: String(params.websiteId), slug: body.slug },
      { status: 202 },
    );
  }),
];

/**
 * Named error cases. Codes and statuses come from contracts/openapi/core-api.yaml and HTTP API
 * Contracts §6; each scenario only touches the operations the contract lists that status for.
 */
export const scenarioHandlers = {
  /** 401 UNAUTHENTICATED on protected calls and /auth/me until signed in. */
  unauthenticated: [
    http.all(`${api}/*`, () => {
      if (mockAuthState === "authenticated") return;
      return errorResponse(401, "UNAUTHENTICATED", "Please sign in again.");
    }),
    http.get(`${config.apiOrigin}/auth/me`, () => unauthenticatedAuthMeResponse()),
  ],
  /** 403 FORBIDDEN (not CSRF) on createJob, retryJob and publishWebsite. */
  forbidden: [
    http.post(`${api}/jobs`, forbidden),
    http.post(`${api}/jobs/:jobId/retry`, forbidden),
    http.post(`${api}/websites/:websiteId/publish`, forbidden),
  ],
  /** 404 NOT_FOUND on getJob, retryJob, getWebsitePreview and publishWebsite. */
  "not-found": [
    http.get(`${api}/jobs/:jobId`, notFound),
    http.post(`${api}/jobs/:jobId/retry`, notFound),
    http.get(`${api}/websites/:websiteId/preview`, notFound),
    http.post(`${api}/websites/:websiteId/publish`, notFound),
  ],
  /**
   * getJob walks QUEUED → PROCESSING → AGGREGATING → GENERATING → PREVIEW_READY, one status per
   * poll, with a skipped-LinkedIn warning (and handles PUBLISHING → PUBLISHED once publish runs).
   */
  "job-progress": [
    http.get(`${api}/jobs/:jobId`, ({ params }) => {
      const jobId = String(params.jobId);
      if (pendingPublish !== null) {
        return HttpResponse.json(nextPublishJob(jobId));
      }
      return HttpResponse.json(nextInSequence(jobId));
    }),
  ],
  /**
   * getJob answers a retryable CV failure until retryJob is called; the retry answers 202 and
   * the job then runs like job-progress.
   */
  "job-failed": [
    http.get(`${api}/jobs/:jobId`, ({ params }) => {
      const jobId = String(params.jobId);
      return HttpResponse.json(jobRetried ? nextInSequence(jobId) : failedJob(jobId));
    }),
    http.post(`${api}/jobs/:jobId/retry`, ({ request, params }) => {
      const rejected = csrfRejected(request);
      if (rejected) return rejected;
      jobRetried = true;
      jobPolls = 1;
      return HttpResponse.json({ ...nextInSequence(String(params.jobId)) }, { status: 202 });
    }),
  ],
  /** 409 SLUG_TAKEN on publishWebsite. */
  "slug-taken": [
    http.post(`${api}/websites/:websiteId/publish`, () =>
      errorResponse(409, "SLUG_TAKEN", fixtures.errorResponse.error.message),
    ),
  ],
  /** First publish attempt answers 409 SLUG_TAKEN; subsequent attempts fall through to 202. */
  "slug-taken-once": [
    http.post(`${api}/websites/:websiteId/publish`, ({ request }) => {
      const rejected = csrfRejected(request);
      if (rejected) return rejected;
      if (!slugTakenUsed) {
        slugTakenUsed = true;
        return errorResponse(409, "SLUG_TAKEN", fixtures.errorResponse.error.message);
      }
      return;
    }),
  ],
  /** Non-retryable CV failure so JobProgress shows the failure banner and Start over. */
  "job-failed-permanent": [
    http.get(`${api}/jobs/:jobId`, ({ params }) =>
      HttpResponse.json({
        jobId: String(params.jobId),
        status: "FAILED",
        tasks: [{ taskId: "task-cv", sourceType: "CV", status: "FAILED" }],
        warnings: [],
        error: {
          code: "SOURCE_UNREADABLE",
          message: "The uploaded CV could not be read.",
          stage: "CV_EXTRACTION",
          retryable: false,
        },
      }),
    ),
  ],
  /** 409 SLUG_CONFLICT on publishWebsite (website already published under another slug). */
  "slug-conflict": [
    http.post(`${api}/websites/:websiteId/publish`, () =>
      errorResponse(
        409,
        "SLUG_CONFLICT",
        "This website is already published under another address.",
      ),
    ),
  ],
  /** 202 accepted, then job polls PUBLISHING → PREVIEW_READY with a publishing failure. */
  "publish-failed": [
    http.post(`${api}/websites/:websiteId/publish`, async ({ request, params }) => {
      const rejected = csrfRejected(request);
      if (rejected) return rejected;
      const body = (await request.json()) as { slug?: unknown };
      if (typeof body.slug !== "string" || body.slug === "") {
        return errorResponse(422, "VALIDATION_ERROR", "Choose an address for your site.", {
          details: [{ field: "slug", message: "Required." }],
        });
      }
      pendingPublish = { slug: body.slug, polls: 0 };
      publishShouldFail = true;
      return HttpResponse.json(
        { ...fixtures.publishResponse, websiteId: String(params.websiteId), slug: body.slug },
        { status: 202 },
      );
    }),
    http.get(`${api}/jobs/:jobId`, ({ params }) => {
      const jobId = String(params.jobId);
      if (pendingPublish !== null) {
        return HttpResponse.json(nextPublishJob(jobId));
      }
      return HttpResponse.json({ ...fixtures.jobStatusResponse, jobId });
    }),
  ],
  /** 413 FILE_TOO_LARGE on createJob. */
  "file-too-large": [
    http.post(`${api}/jobs`, () =>
      errorResponse(413, "FILE_TOO_LARGE", "That file is too large. Upload a smaller file."),
    ),
  ],
  /** 415 UNSUPPORTED_FILE_TYPE on createJob. */
  "unsupported-file-type": [
    http.post(`${api}/jobs`, () =>
      errorResponse(415, "UNSUPPORTED_FILE_TYPE", "Upload your CV as a PDF or DOCX file."),
    ),
  ],
  /** listWebsites answers no sites: the My sites empty state (FE-34). */
  "my-sites-empty": [http.get(`${api}/websites`, () => HttpResponse.json({ websites: [] }))],
  /** listWebsites answers one site per website status (FE-34). */
  "my-sites-all-statuses": [
    http.get(`${api}/websites`, () => HttpResponse.json(fixtures.websiteListAllStatuses)),
  ],
  /** 422 VALIDATION_ERROR with field details on createJob and publishWebsite. */
  "validation-error": [
    http.post(`${api}/jobs`, () =>
      errorResponse(422, "VALIDATION_ERROR", "Some fields need attention.", {
        details: [{ field: "githubUsername", message: "This is not a valid GitHub username." }],
      }),
    ),
    http.post(`${api}/websites/:websiteId/publish`, () =>
      errorResponse(422, "VALIDATION_ERROR", "Some fields need attention.", {
        details: [{ field: "slug", message: "Use lowercase letters, digits and hyphens." }],
      }),
    ),
  ],
} satisfies Record<string, HttpHandler[]>;

export type MockScenario = keyof typeof scenarioHandlers;

export const MOCK_SCENARIOS = Object.keys(scenarioHandlers) as MockScenario[];

export function isMockScenario(value: string): value is MockScenario {
  return Object.hasOwn(scenarioHandlers, value);
}

function forbidden() {
  return errorResponse(403, "FORBIDDEN", "You don't have permission to do that.");
}

function notFound() {
  return errorResponse(404, "NOT_FOUND", "We couldn't find that.");
}
