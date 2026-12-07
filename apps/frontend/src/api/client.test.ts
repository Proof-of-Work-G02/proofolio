import { http, HttpResponse } from "msw";
import { server, setupMockServer } from "../test/mockServer.ts";
import { createApiClient } from "./client.ts";
import { createAuthMeCsrfSource } from "./csrf.ts";
import { ApiError, NetworkError, isApiError } from "./errors.ts";
import { errorResponse } from "./mocks/handlers.ts";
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

  it("maps 409 SLUG_TAKEN and NOT_READY", async () => {
    server.use(
      http.post(`${API}/websites/:id/publish`, () =>
        HttpResponse.json(fixtures.errorResponse, { status: 409 }),
      ),
      http.get(`${API}/websites/:id/preview`, () =>
        errorResponse(409, "NOT_READY", "Your site is still being generated."),
      ),
    );
    const client = makeClient();
    expect(await rejection(client.publishWebsite("w", { slug: "alex-popescu" }))).toMatchObject({
      code: "SLUG_TAKEN",
      requestId: "req-123",
    });
    expect(await rejection(client.getWebsitePreview("w"))).toMatchObject({ code: "NOT_READY" });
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
