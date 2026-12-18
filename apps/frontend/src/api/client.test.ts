import { http, HttpResponse } from "msw";
import { server, setupMockServer } from "../test/mockServer.ts";
import { createApiClient } from "./client.ts";
import { createAuthMeCsrfSource } from "./csrf.ts";
import { ApiError, NetworkError, isApiError } from "./errors.ts";
import { errorResponse, scenarioHandlers } from "./mocks/handlers.ts";
import { fixtures, MOCK_CSRF_TOKEN } from "./mocks/fixtures.ts";

setupMockServer();

const API = "http://localhost:8000/api";
const AUTH_ME = "http://localhost:8000/auth/me";

function makeClient() {
  return createApiClient({ baseUrl: API, csrf: createAuthMeCsrfSource({ url: AUTH_ME }) });
}

const cv = () => new File(["%PDF-1.7"], "cv.pdf", { type: "application/pdf" });

async function rejection(promise: Promise<unknown>): Promise<unknown> {
  try {
    await promise;
  } catch (error) {
    return error;
  }
  throw new Error("Expected the promise to reject.");
}

describe("api client: happy path against the contract examples", () => {
  /** Replaces POST /api/jobs with a handler that records the request it got. */
  function captureCreateJob() {
    const seen: { form?: FormData; csrf?: string | null } = {};
    server.use(
      http.post(`${API}/jobs`, async ({ request }) => {
        seen.form = await request.formData();
        seen.csrf = request.headers.get("X-CSRF-Token");
        return HttpResponse.json(fixtures.createJobResponse, { status: 202 });
      }),
    );
    return seen;
  }

  it("createJob sends multipart fields and the CSRF token", async () => {
    const seen = captureCreateJob();
    const result = await makeClient().createJob({
      cv: cv(),
      templateId: "classic",
      githubUsername: "  alex-popescu-dev ",
      linkedinPdf: new File(["%PDF"], "linkedin.pdf", { type: "application/pdf" }),
    });

    expect(result).toEqual(fixtures.createJobResponse);
    expect(seen.csrf).toBe(MOCK_CSRF_TOKEN);
    expect(seen.form?.get("templateId")).toBe("classic");
    expect(seen.form?.get("githubUsername")).toBe("alex-popescu-dev");
    // jsdom and Node have different File classes, so check the shape, not the class.
    expect(seen.form?.get("cv")).toMatchObject({ size: 8, type: "application/pdf" });
    expect(seen.form?.get("linkedinPdf")).toMatchObject({ size: 4, type: "application/pdf" });
  });

  it("createJob leaves out optional sources that were not given", async () => {
    const seen = captureCreateJob();
    await makeClient().createJob({ cv: cv(), templateId: "classic", githubUsername: " " });
    expect(seen.form?.has("githubUsername")).toBe(false);
    expect(seen.form?.has("linkedinPdf")).toBe(false);
  });

  it("sends the session cookie on every call", async () => {
    // Node's Request drops `credentials`, so check what the client passes to fetch.
    const spy = vi.fn<typeof fetch>((input, init) => globalThis.fetch(input, init));
    const client = createApiClient({
      baseUrl: API,
      csrf: createAuthMeCsrfSource({ url: AUTH_ME, fetch: spy }),
      fetch: spy,
    });
    await client.listTemplates();
    await client.publishWebsite("w", { slug: "a" });
    expect(spy).toHaveBeenCalledTimes(3); // templates, /auth/me, publish
    for (const [, init] of spy.mock.calls) expect(init?.credentials).toBe("include");
  });

  it("getJob returns the job status", async () => {
    const job = await makeClient().getJob("job-456");
    expect(job).toEqual(fixtures.jobStatusResponse);
    expect(job.warnings).toEqual([]);
  });

  it("encodes ids in the path", async () => {
    const job = await makeClient().getJob("a/b?c");
    expect(job.jobId).toBe("a/b?c");
  });

  it("rejects an empty id without calling the server", () => {
    expect(() => makeClient().getJob("")).toThrow(TypeError);
  });

  it("listTemplates returns the template cards", async () => {
    expect(await makeClient().listTemplates()).toEqual(fixtures.templateListResponse);
  });

  it("listWebsites returns My sites", async () => {
    expect(await makeClient().listWebsites()).toEqual(fixtures.websiteListResponse);
  });

  it("getWebsitePreview returns the flat WebsitePreview", async () => {
    const preview = await makeClient().getWebsitePreview("website-456");
    expect(preview).toEqual(fixtures.websitePreview);
    expect(preview).not.toHaveProperty("draft");
  });

  it("updateWebsiteSection puts the section data with the CSRF token", async () => {
    const seen: { body?: unknown; csrf?: string | null; method?: string } = {};
    server.use(
      http.put(`${API}/websites/:websiteId/sections/:sectionId`, async ({ request, params }) => {
        seen.body = await request.json();
        seen.csrf = request.headers.get("X-CSRF-Token");
        seen.method = request.method;
        return HttpResponse.json({
          ...fixtures.websitePreview,
          websiteId: String(params.websiteId),
        });
      }),
    );
    const result = await makeClient().updateWebsiteSection("website-456", "about", {
      data: { text: "New." },
      baseData: { text: "Old." },
    });
    expect(seen).toEqual({
      body: { data: { text: "New." }, baseData: { text: "Old." } },
      csrf: MOCK_CSRF_TOKEN,
      method: "PUT",
    });
    expect(result.websiteId).toBe("website-456");
  });

  it("updateWebsiteSection surfaces the 422 field details", async () => {
    server.use(
      http.put(`${API}/websites/:websiteId/sections/:sectionId`, () =>
        errorResponse(422, "VALIDATION_ERROR", "Invalid request fields.", {
          details: [{ field: "text", message: "Required." }],
        }),
      ),
    );
    const error = await rejection(
      makeClient().updateWebsiteSection("website-456", "about", { data: {}, baseData: {} }),
    );
    expect(error).toMatchObject({ status: 422, code: "VALIDATION_ERROR" });
    expect((error as ApiError).details).toEqual([{ field: "text", message: "Required." }]);
  });

  it("publishWebsite posts the slug as JSON and returns PUBLISHING", async () => {
    const result = await makeClient().publishWebsite("website-456", { slug: "alex-popescu" });
    expect(result).toEqual({
      websiteId: "website-456",
      slug: "alex-popescu",
      status: "PUBLISHING",
    });
  });

  it("publishWebsite accepts the 200 PUBLISHED answer to a repeat", async () => {
    const published = {
      websiteId: "website-456",
      slug: "alex-popescu",
      status: "PUBLISHED",
      url: "https://alex-popescu.ourdomain.com",
    };
    server.use(http.post(`${API}/websites/:id/publish`, () => HttpResponse.json(published)));
    expect(await makeClient().publishWebsite("website-456", { slug: "alex-popescu" })).toEqual(
      published,
    );
  });

  it("retryJob returns the job on 202", async () => {
    const retried = { ...fixtures.jobStatusResponse, status: "PROCESSING" };
    server.use(
      http.post(`${API}/jobs/:jobId/retry`, () => HttpResponse.json(retried, { status: 202 })),
    );
    expect(await makeClient().retryJob("job-456")).toEqual(retried);
  });
});

describe("api client: errors", () => {
  it("turns a contract error body into ApiError with code and requestId", async () => {
    const error = await rejection(makeClient().retryJob("job-456"));
    expect(error).toBeInstanceOf(ApiError);
    expect(isApiError(error, "JOB_NOT_RETRYABLE")).toBe(true);
    expect(error).toMatchObject({ status: 409, message: "This job can't be retried." });
    expect((error as ApiError).requestId).toMatch(/^req-mock-/);
  });

  it("maps 409 NOT_READY from the preview", async () => {
    server.use(
      http.get(`${API}/websites/:id/preview`, () =>
        errorResponse(409, "NOT_READY", "Your site is still being generated."),
      ),
    );
    expect(await rejection(makeClient().getWebsitePreview("w"))).toMatchObject({
      code: "NOT_READY",
    });
  });

  it("keeps VALIDATION_ERROR details", async () => {
    const error = await rejection(makeClient().publishWebsite("w", { slug: "" }));
    expect(error).toMatchObject({
      status: 422,
      code: "VALIDATION_ERROR",
      details: [{ field: "slug", message: "Required." }],
    });
  });

  it("reads Retry-After on 429 RATE_LIMITED", async () => {
    server.use(
      http.post(`${API}/jobs`, () =>
        errorResponse(429, "RATE_LIMITED", "Too many uploads.", {
          headers: { "Retry-After": "30" },
        }),
      ),
    );
    const error = await rejection(makeClient().createJob({ cv: cv(), templateId: "classic" }));
    expect(error).toMatchObject({ code: "RATE_LIMITED", retryAfterSeconds: 30 });
  });

  it("handles a non-contract error body (e.g. a proxy page) with code null", async () => {
    server.use(
      http.get(
        `${API}/templates`,
        () =>
          new HttpResponse("<html>Bad gateway</html>", {
            status: 502,
            headers: { "Content-Type": "text/html", "X-Request-Id": "req-proxy" },
          }),
      ),
    );
    const error = await rejection(makeClient().listTemplates());
    expect(error).toMatchObject({ status: 502, code: null, requestId: "req-proxy" });
  });

  it("throws NetworkError when there is no response", async () => {
    server.use(http.get(`${API}/websites`, () => HttpResponse.error()));
    expect(await rejection(makeClient().listWebsites())).toBeInstanceOf(NetworkError);
  });

  it("rejects with the abort reason when the caller aborts", async () => {
    const controller = new AbortController();
    controller.abort();
    const error = await rejection(makeClient().getJob("job-456", { signal: controller.signal }));
    expect(error).toBe(controller.signal.reason);
  });

  it("does not retry POST /api/jobs on its own", async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/jobs`, () => {
        calls += 1;
        return errorResponse(500, "INTERNAL_ERROR", "Something went wrong.");
      }),
    );
    await rejection(makeClient().createJob({ cv: cv(), templateId: "classic" }));
    expect(calls).toBe(1);
  });
});

describe("api client: one test per error status (mock scenarios)", () => {
  it("401 UNAUTHENTICATED calls onUnauthenticated, then throws", async () => {
    server.use(...scenarioHandlers.unauthenticated);
    const onUnauthenticated = vi.fn();
    const client = createApiClient({
      baseUrl: API,
      csrf: createAuthMeCsrfSource({ url: AUTH_ME }),
      onUnauthenticated,
    });
    const error = await rejection(client.getJob("job-456"));
    expect(error).toMatchObject({ status: 401, code: "UNAUTHENTICATED" });
    expect(onUnauthenticated).toHaveBeenCalledExactlyOnceWith(error);
  });

  it("a 401 from the CSRF fetch (/auth/me) does not call onUnauthenticated", async () => {
    server.use(http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in.")));
    const onUnauthenticated = vi.fn();
    const client = createApiClient({
      baseUrl: API,
      csrf: createAuthMeCsrfSource({ url: AUTH_ME }),
      onUnauthenticated,
    });
    expect(await rejection(client.retryJob("job-456"))).toMatchObject({ status: 401 });
    expect(onUnauthenticated).not.toHaveBeenCalled();
  });

  it("403 FORBIDDEN (not CSRF) keeps the CSRF token", async () => {
    server.use(...scenarioHandlers.forbidden);
    let authMeCalls = 0;
    server.events.on("request:start", ({ request }) => {
      if (request.url === AUTH_ME) authMeCalls += 1;
    });
    const client = makeClient();
    for (let i = 0; i < 2; i += 1) {
      expect(await rejection(client.publishWebsite("w", { slug: "a" }))).toMatchObject({
        status: 403,
        code: "FORBIDDEN",
      });
    }
    server.events.removeAllListeners();
    expect(authMeCalls).toBe(1);
  });

  it("404 NOT_FOUND", async () => {
    server.use(...scenarioHandlers["not-found"]);
    expect(await rejection(makeClient().getJob("job-999"))).toMatchObject({
      status: 404,
      code: "NOT_FOUND",
    });
  });

  it("409 SLUG_TAKEN on publish", async () => {
    server.use(...scenarioHandlers["slug-taken"]);
    const error = await rejection(makeClient().publishWebsite("w", { slug: "alex-popescu" }));
    expect(error).toMatchObject({
      status: 409,
      code: "SLUG_TAKEN",
      message: "The requested subdomain is unavailable.",
    });
    expect((error as ApiError).requestId).toMatch(/^req-mock-/);
  });

  it("413 FILE_TOO_LARGE on createJob", async () => {
    server.use(...scenarioHandlers["file-too-large"]);
    expect(
      await rejection(makeClient().createJob({ cv: cv(), templateId: "classic" })),
    ).toMatchObject({ status: 413, code: "FILE_TOO_LARGE" });
  });

  it("415 UNSUPPORTED_FILE_TYPE on createJob", async () => {
    server.use(...scenarioHandlers["unsupported-file-type"]);
    expect(
      await rejection(makeClient().createJob({ cv: cv(), templateId: "classic" })),
    ).toMatchObject({ status: 415, code: "UNSUPPORTED_FILE_TYPE" });
  });

  it("422 VALIDATION_ERROR with field details", async () => {
    server.use(...scenarioHandlers["validation-error"]);
    expect(
      await rejection(
        makeClient().createJob({ cv: cv(), templateId: "classic", githubUsername: "-bad-" }),
      ),
    ).toMatchObject({
      status: 422,
      code: "VALIDATION_ERROR",
      details: [{ field: "githubUsername", message: "This is not a valid GitHub username." }],
    });
  });
});

describe("api client: CSRF token", () => {
  it("fetches the token once and reuses it", async () => {
    let authMeCalls = 0;
    server.use(
      http.get(AUTH_ME, () => {
        authMeCalls += 1;
        return HttpResponse.json({ csrfToken: MOCK_CSRF_TOKEN });
      }),
    );
    const client = makeClient();
    await client.publishWebsite("w", { slug: "a" });
    await rejection(client.retryJob("j"));
    expect(authMeCalls).toBe(1);
  });

  it("does not ask for a token on GET requests", async () => {
    server.use(http.get(AUTH_ME, () => HttpResponse.error()));
    await expect(makeClient().listTemplates()).resolves.toBeDefined();
  });

  it("refetches the token after 403 CSRF_INVALID", async () => {
    const tokens = ["stale-token", MOCK_CSRF_TOKEN];
    server.use(http.get(AUTH_ME, () => HttpResponse.json({ csrfToken: tokens.shift() })));
    const client = makeClient();
    const first = await rejection(client.publishWebsite("w", { slug: "a" }));
    expect(isApiError(first, "CSRF_INVALID")).toBe(true);
    await expect(client.publishWebsite("w", { slug: "a" })).resolves.toMatchObject({
      status: "PUBLISHING",
    });
  });

  it("surfaces 401 from /auth/me as UNAUTHENTICATED and tries again next time", async () => {
    server.use(
      http.get(AUTH_ME, () => errorResponse(401, "UNAUTHENTICATED", "Please sign in."), {
        once: true,
      }),
    );
    const client = makeClient();
    expect(await rejection(client.publishWebsite("w", { slug: "a" }))).toMatchObject({
      status: 401,
      code: "UNAUTHENTICATED",
    });
    await expect(client.publishWebsite("w", { slug: "a" })).resolves.toBeDefined();
  });

  it("fails clearly when /auth/me has no csrfToken", async () => {
    server.use(http.get(AUTH_ME, () => HttpResponse.json({})));
    const error = await rejection(makeClient().publishWebsite("w", { slug: "a" }));
    expect(error).toBeInstanceOf(Error);
    expect((error as Error).message).toMatch(/csrfToken/);
  });
});
