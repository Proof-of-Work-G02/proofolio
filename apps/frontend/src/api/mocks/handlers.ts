/**
 * MSW request handlers for the Core Backend public API (contracts/openapi/core-api.yaml).
 * They answer the happy path with the contract examples. Override one in a test with
 * `server.use(...)` to simulate an error.
 *
 * Usable in tests (msw/node, see src/test/mockServer.ts). Not wired into `npm run dev`.
 */
import type { ErrorCode, ErrorResponse } from "@proofolio/contract-types";
import { http, HttpResponse } from "msw";
import { config } from "../../config.ts";
import { fixtures, MOCK_CSRF_TOKEN } from "./fixtures.ts";

const api = config.apiBaseUrl;

let requestCounter = 0;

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
  // PROVISIONAL: /auth/me is not specified yet (BE-10). Only csrfToken is mocked.
  http.get(`${config.apiOrigin}/auth/me`, () => HttpResponse.json({ csrfToken: MOCK_CSRF_TOKEN })),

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
