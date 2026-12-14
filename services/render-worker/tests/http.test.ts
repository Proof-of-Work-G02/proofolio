import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";
import { PAYLOAD_LIMIT_BYTES, RENDERER_VERSION } from "../src/config";
import { signRequest } from "../src/hmac";
import { createRequestListener } from "../src/http";
import { handler } from "../src/lambda";
import { assertMatches } from "./contract";
import { sampleEvent } from "./helpers";

const secret = "test-secret-do-not-use-in-production";
let server: Server;
let baseUrl: string;

beforeAll(async () => {
  vi.spyOn(console, "log").mockImplementation(() => undefined);
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  server = createServer(createRequestListener(secret));
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

afterAll(async () => {
  await new Promise((resolve) => server.close(resolve));
  vi.restoreAllMocks();
});

function signedHeaders(body: string, path = "/render", key = secret, timestamp?: number) {
  const ts = String(timestamp ?? Math.floor(Date.now() / 1000));
  return {
    "Content-Type": "application/json",
    "X-Service-Timestamp": ts,
    "X-Service-Signature": signRequest(key, {
      method: "POST",
      pathWithQuery: path,
      timestamp: ts,
      body: Buffer.from(body, "utf8"),
    }),
  };
}

async function post(body: string, headers: Record<string, string>) {
  const response = await fetch(`${baseUrl}/render`, { method: "POST", headers, body });
  return { response, json: (await response.json()) as Record<string, unknown> };
}

describe("HTTP entry point", () => {
  it("GET /health answers ok without a signature", async () => {
    const response = await fetch(`${baseUrl}/health`);
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ status: "ok" });
  });

  it("POST /render returns the files with X-Renderer-Version, same as the Lambda handler", async () => {
    const body = JSON.stringify(sampleEvent);
    const { response, json } = await post(body, {
      ...signedHeaders(body),
      "X-Request-Id": "req-http-1",
    });
    expect(response.status).toBe(200);
    expect(response.headers.get("x-renderer-version")).toBe(RENDERER_VERSION);
    expect(response.headers.get("x-request-id")).toBe("req-http-1");
    assertMatches("render-response", json);

    const lambda = await handler(structuredClone(sampleEvent), { awsRequestId: "req-lambda-1" });
    assertMatches("render-response", lambda);
    expect(lambda).toEqual(json);
  });

  it("the Lambda handler returns an ErrorResponse body for an invalid event", async () => {
    const result = await handler({ templateId: "classic" }, { awsRequestId: "req-lambda-2" });
    assertMatches("error-response", result);
    expect(result).toMatchObject({
      error: { code: "VALIDATION_ERROR", requestId: "req-lambda-2" },
    });
  });

  it.each([
    ["no signature", () => ({ "Content-Type": "application/json" })],
    ["wrong secret", (body: string) => signedHeaders(body, "/render", "another-secret")],
    ["signed for another path", (body: string) => signedHeaders(body, "/render?x=1")],
    [
      "expired timestamp",
      (body: string) => signedHeaders(body, "/render", secret, Math.floor(Date.now() / 1000) - 61),
    ],
  ])("401 UNAUTHENTICATED: %s", async (_name, headersFor) => {
    const body = JSON.stringify(sampleEvent);
    const { response, json } = await post(body, headersFor(body));
    expect(response.status).toBe(401);
    assertMatches("error-response", json);
    expect(json).toMatchObject({ error: { code: "UNAUTHENTICATED" } });
  });

  it("401 when the body was changed after signing", async () => {
    const body = JSON.stringify(sampleEvent);
    const { response } = await post(body.replace("Alex", "Alan"), signedHeaders(body));
    expect(response.status).toBe(401);
  });

  it("400 BAD_REQUEST for a signed body that is not JSON", async () => {
    const { response, json } = await post("{not json", signedHeaders("{not json"));
    expect(response.status).toBe(400);
    assertMatches("error-response", json);
  });

  it("422 VALIDATION_ERROR and 404 NOT_FOUND come through with the renderer version", async () => {
    const invalid = JSON.stringify({ ...sampleEvent, draft: { schemaVersion: 1 } });
    const first = await post(invalid, signedHeaders(invalid));
    expect(first.response.status).toBe(422);
    assertMatches("error-response", first.json);

    const unknown = JSON.stringify({ ...sampleEvent, templateVersion: "9.0.0" });
    const second = await post(unknown, signedHeaders(unknown));
    expect(second.response.status).toBe(404);
    assertMatches("error-response", second.json);
  });

  it("413 FILE_TOO_LARGE for a request over 6 MB, before checking the signature", async () => {
    const body = JSON.stringify({ padding: "x".repeat(PAYLOAD_LIMIT_BYTES) });
    const { response, json } = await post(body, { "Content-Type": "application/json" });
    expect(response.status).toBe(413);
    assertMatches("error-response", json);
    expect(json).toMatchObject({ error: { code: "FILE_TOO_LARGE" } });
  });

  it("404 for any other route", async () => {
    const response = await fetch(`${baseUrl}/render`);
    expect(response.status).toBe(404);
    assertMatches("error-response", await response.json());
  });
});
