/** Error codes this service may return; all come from contracts/schemas/common/error-code.schema.json. */
export type WorkerErrorCode =
  | "BAD_REQUEST"
  | "UNAUTHENTICATED"
  | "NOT_FOUND"
  | "FILE_TOO_LARGE"
  | "VALIDATION_ERROR"
  | "PUBLISH_ASSET_ERROR";

export interface ErrorDetail {
  field: string;
  message: string;
}

/** `ErrorResponse` (contracts/schemas/http/error-response.schema.json). */
export interface ErrorResponse {
  error: {
    code: WorkerErrorCode;
    message: string;
    requestId: string;
    details?: ErrorDetail[];
  };
}

const MAX_MESSAGE_LENGTH = 500;

export function truncateMessage(message: string): string {
  return message.length > MAX_MESSAGE_LENGTH
    ? `${message.slice(0, MAX_MESSAGE_LENGTH - 1)}…`
    : message;
}

export function errorBody(
  code: WorkerErrorCode,
  message: string,
  requestId: string,
  details?: ErrorDetail[],
): ErrorResponse {
  return {
    error: {
      code,
      message: truncateMessage(message),
      requestId,
      ...(details && details.length > 0 ? { details } : {}),
    },
  };
}
