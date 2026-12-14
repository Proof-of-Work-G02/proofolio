import { randomUUID } from "node:crypto";
import type { IncomingMessage, RequestListener, ServerResponse } from "node:http";
import { PAYLOAD_LIMIT_BYTES, RENDERER_VERSION } from "./config";
import { errorBody, type ErrorResponse } from "./errors";
import { verifyRequest } from "./hmac";
import { log } from "./log";
import { render } from "./render";

const REQUEST_ID_HEADER = "x-request-id";

function requestIdOf(request: IncomingMessage): string {
  const supplied = request.headers[REQUEST_ID_HEADER];
  return typeof supplied === "string" && /^[\x21-\x7e]{1,128}$/.test(supplied)
    ? supplied
    : randomUUID();
}

function send(
  response: ServerResponse,
  status: number,
  body: unknown,
  requestId: string,
  extraHeaders: Record<string, string> = {},
): void {
  const payload = JSON.stringify(body);
  response.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": Buffer.byteLength(payload),
    "X-Request-Id": requestId,
    ...extraHeaders,
  });
  response.end(payload);
}

class TooLargeError extends Error {}

function readBody(request: IncomingMessage): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const declared = Number(request.headers["content-length"]);
    if (Number.isFinite(declared) && declared > PAYLOAD_LIMIT_BYTES) {
      reject(new TooLargeError());
      return;
    }
    const chunks: Buffer[] = [];
    let size = 0;
    request.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > PAYLOAD_LIMIT_BYTES) {
        reject(new TooLargeError());
        request.removeAllListeners("data");
        request.resume();
        return;
      }
      chunks.push(chunk);
    });
    request.on("end", () => resolve(Buffer.concat(chunks)));
    request.on("error", reject);
  });
}

function header(request: IncomingMessage, name: string): string | undefined {
  const value = request.headers[name];
  return typeof value === "string" ? value : undefined;
}

/**
 * HTTP entry point for Docker Compose: `GET /health` and HMAC-signed `POST /render`
 * (contracts/openapi/render-worker-api.yaml). Calls the same `render()` as the Lambda handler.
 */
export function createRequestListener(secret: string): RequestListener {
  if (!secret) throw new Error("INTERNAL_SERVICE_SECRET is required.");

  return (request, response) => {
    const requestId = requestIdOf(request);
    const pathWithQuery = request.url ?? "/";
    const path = pathWithQuery.split("?")[0];

    if (request.method === "GET" && path === "/health") {
      send(response, 200, { status: "ok" }, requestId);
      return;
    }
    if (request.method !== "POST" || path !== "/render") {
      send(response, 404, errorBody("NOT_FOUND", "Not found.", requestId), requestId);
      return;
    }

    readBody(request).then(
      (body) => {
        const verdict = verifyRequest(secret, {
          method: request.method ?? "POST",
          pathWithQuery,
          timestamp: header(request, "x-service-timestamp"),
          actorUserId: header(request, "x-actor-user-id"),
          body,
          signature: header(request, "x-service-signature"),
        });
        if (verdict !== "valid") {
          log("WARN", "render.unauthenticated", "Rejected an unsigned or badly signed request.", {
            requestId,
            errorCode: "UNAUTHENTICATED",
            reason: verdict,
          });
          send(
            response,
            401,
            errorBody("UNAUTHENTICATED", "Invalid service signature.", requestId),
            requestId,
          );
          return;
        }

        let parsed: unknown;
        try {
          parsed = JSON.parse(body.toString("utf8"));
        } catch {
          send(
            response,
            400,
            errorBody("BAD_REQUEST", "The body is not valid JSON.", requestId),
            requestId,
          );
          return;
        }

        const outcome = render(parsed, requestId);
        send(response, outcome.status, outcome.body, requestId, {
          "X-Renderer-Version": RENDERER_VERSION,
        });
      },
      (error: unknown) => {
        if (error instanceof TooLargeError) {
          const body: ErrorResponse = errorBody(
            "FILE_TOO_LARGE",
            "The request is over the 6 MB limit.",
            requestId,
          );
          response.setHeader("Connection", "close");
          send(response, 413, body, requestId);
          return;
        }
        log("ERROR", "render.failed", "Could not read the request body.", { requestId });
        if (!response.headersSent) {
          send(
            response,
            400,
            errorBody("BAD_REQUEST", "Could not read the request.", requestId),
            requestId,
          );
        }
      },
    );
  };
}
