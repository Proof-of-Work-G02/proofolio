import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { SIGNATURE_MAX_AGE_SECONDS } from "./config";

/**
 * Node verifier for the BE-10 service-to-service signature (contracts/README.md, "Service-to-service
 * signing"; Python twin: services/_shared/python/proofolio_http_auth/signing.py). Must pass the
 * shared vectors in contracts/hmac/test-vectors.json.
 */
export interface SignedRequest {
  method: string;
  /** Path plus query string exactly as received, for example `/render`. */
  pathWithQuery: string;
  timestamp: string | undefined;
  /** `X-Actor-User-Id`, empty or undefined when absent. */
  actorUserId?: string | undefined;
  body: Buffer;
  signature: string | undefined;
}

export type VerifyResult = "valid" | "invalid" | "expired";

export function canonicalRequest(
  request: Pick<SignedRequest, "method" | "pathWithQuery" | "actorUserId" | "body"> & {
    timestamp: string;
  },
): string {
  const bodyHash = createHash("sha256").update(request.body).digest("hex");
  return [
    request.method.toUpperCase(),
    request.pathWithQuery,
    request.timestamp,
    request.actorUserId ?? "",
    bodyHash,
  ].join("\n");
}

export function signRequest(
  secret: string,
  request: Parameters<typeof canonicalRequest>[0],
): string {
  return `v1=${createHmac("sha256", secret).update(canonicalRequest(request)).digest("hex")}`;
}

export function verifyRequest(
  secret: string,
  request: SignedRequest,
  nowSeconds: number = Math.floor(Date.now() / 1000),
): VerifyResult {
  const { timestamp, signature } = request;
  if (!timestamp || !signature || !/^[0-9]+$/.test(timestamp)) return "invalid";
  const issued = Number(timestamp);
  if (String(issued) !== timestamp) return "invalid";
  if (Math.abs(nowSeconds - issued) > SIGNATURE_MAX_AGE_SECONDS) return "expired";

  const expected = Buffer.from(signRequest(secret, { ...request, timestamp }), "utf8");
  const received = Buffer.from(signature, "utf8");
  // timingSafeEqual needs equal lengths; the length of a well-formed signature is public anyway.
  if (expected.length !== received.length) return "invalid";
  return timingSafeEqual(expected, received) ? "valid" : "invalid";
}
