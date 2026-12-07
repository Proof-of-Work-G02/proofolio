import type { ErrorCode, ErrorResponse } from "@proofolio/contract-types";

/** One field-level problem of a 422 VALIDATION_ERROR (HTTP API Contracts §6). */
export type ErrorDetail = NonNullable<ErrorResponse["error"]["details"]>[number];

/**
 * The Core Backend answered with a non-2xx status (or a 2xx body that is not JSON).
 *
 * Branch on `code`, never on `message` (Communication Standards §6.4). `message` is the
 * server's user-safe text when the body is a contract ErrorResponse.
 */
export class ApiError extends Error {
  override readonly name = "ApiError";
  /** HTTP status, for example 409. */
  readonly status: number;
  /**
   * Error code from the body. `null` when the body is not an ErrorResponse, for example an
   * HTML page from a proxy in front of the backend.
   */
  readonly code: ErrorCode | null;
  /** From the body, or the X-Request-Id header. Show it to the user for support. */
  readonly requestId: string | null;
  /** Field-level problems, only for 422 VALIDATION_ERROR. Empty otherwise. */
  readonly details: readonly ErrorDetail[];
  /** Seconds from the Retry-After header, only on 429 RATE_LIMITED. */
  readonly retryAfterSeconds: number | null;

  constructor(init: {
    status: number;
    code: ErrorCode | null;
    message: string;
    requestId: string | null;
    details?: readonly ErrorDetail[];
    retryAfterSeconds?: number | null;
  }) {
    super(init.message);
    this.status = init.status;
    this.code = init.code;
    this.requestId = init.requestId;
    this.details = init.details ?? [];
    this.retryAfterSeconds = init.retryAfterSeconds ?? null;
  }
}

/** The request never got an HTTP response: offline, DNS, CORS or a refused connection. */
export class NetworkError extends Error {
  override readonly name = "NetworkError";

  constructor(cause: unknown) {
    super("Could not reach the server. Check your connection and try again.", { cause });
  }
}

export function isApiError(value: unknown, code?: ErrorCode): value is ApiError {
  return value instanceof ApiError && (code === undefined || value.code === code);
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  if (typeof body !== "object" || body === null || !("error" in body)) return false;
  const error = body.error;
  return (
    typeof error === "object" &&
    error !== null &&
    "code" in error &&
    typeof error.code === "string" &&
    "message" in error &&
    typeof error.message === "string"
  );
}

function parseRetryAfter(header: string | null): number | null {
  if (header === null) return null;
  const seconds = Number(header);
  // The contract sends whole seconds (core-api.yaml, RateLimited). Ignore HTTP dates.
  return Number.isInteger(seconds) && seconds > 0 ? seconds : null;
}

/** Turns a non-2xx response into an ApiError. Reads the body. */
export async function toApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Not JSON: keep body null and fall back to the status line.
  }
  const headerRequestId = response.headers.get("X-Request-Id");
  const retryAfterSeconds = parseRetryAfter(response.headers.get("Retry-After"));

  if (isErrorResponse(body)) {
    const { code, message, requestId, details } = body.error;
    return new ApiError({
      status: response.status,
      code,
      message,
      requestId: requestId || headerRequestId,
      details: details ?? [],
      retryAfterSeconds,
    });
  }
  return new ApiError({
    status: response.status,
    code: null,
    message: `Unexpected response from the server (HTTP ${response.status}).`,
    requestId: headerRequestId,
    retryAfterSeconds,
  });
}
