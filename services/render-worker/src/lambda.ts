import { randomUUID } from "node:crypto";
import type { ErrorResponse } from "./errors";
import { render, type RenderResponse } from "./render";

interface LambdaContext {
  awsRequestId?: string;
}

/**
 * AWS Lambda entry point (container image, invoked with IAM by the Website Service role; no HMAC).
 * The event is the `RenderRequest` JSON. The result is the `RenderResponse` on success, or the
 * standard `ErrorResponse` body otherwise: Lambda has no status code, so the caller reads
 * `error.code` (`VALIDATION_ERROR`, `NOT_FOUND`, `PUBLISH_ASSET_ERROR`).
 */
export async function handler(
  event: unknown,
  context: LambdaContext = {},
): Promise<RenderResponse | ErrorResponse> {
  return render(event, context.awsRequestId ?? randomUUID()).body;
}
