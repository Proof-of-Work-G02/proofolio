/**
 * MSW request handlers for the Core Backend public API (contracts/openapi/core-api.yaml).
 * `handlers` answer the happy path with the contract examples. `scenarioHandlers` holds one
 * named error case per contract status; put it in front of `handlers` to trigger it:
 * `server.use(...scenarioHandlers["slug-taken"])` in a test, or `?mock=slug-taken` in
 * `npm run dev:mock` (see browser.ts).
 *
 * Used by tests (msw/node, src/test/mockServer.ts) and by the dev:mock browser worker.
 */
import type { ErrorCode, ErrorResponse } from "@proofolio/contract-types";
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
    return HttpResponse.json(fixtures.createJobResponse, { status: 202 });
  }),

  http.get(`${api}/jobs/:jobId`, ({ params }) =>
    HttpResponse.json({ ...fixtures.jobStatusResponse, jobId: String(params.jobId) }),
  ),

  http.post(`${api}/jobs/:jobId/retry`, ({ request }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    return errorResponse(409, "JOB_NOT_RETRYABLE", "This job can't be retried.");
  }),

  http.get(`${api}/templates`, () => HttpResponse.json(fixtures.templateListResponse)),

  http.get(`${api}/websites`, () => HttpResponse.json(fixtures.websiteListResponse)),

  http.get(`${api}/websites/:websiteId/preview`, ({ params }) =>
    HttpResponse.json({ ...fixtures.websitePreview, websiteId: String(params.websiteId) }),
  ),

  http.post(`${api}/websites/:websiteId/publish`, async ({ request, params }) => {
    const rejected = csrfRejected(request);
    if (rejected) return rejected;
    const body = (await request.json()) as { slug?: unknown };
    if (typeof body.slug !== "string" || body.slug === "") {
      return errorResponse(422, "VALIDATION_ERROR", "Choose an address for your site.", {
        details: [{ field: "slug", message: "Required." }],
      });
    }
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
  /** 401 UNAUTHENTICATED on protected calls and /auth/me (expired session). */
  unauthenticated: [
    http.all(`${api}/*`, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in again.")),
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
  /** 409 SLUG_TAKEN on publishWebsite. */
  "slug-taken": [
    http.post(`${api}/websites/:websiteId/publish`, () =>
      errorResponse(409, "SLUG_TAKEN", fixtures.errorResponse.error.message),
    ),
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
