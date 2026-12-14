import { describe, expect, it } from "vitest";
import { canonicalRequest, verifyRequest } from "../src/hmac";
import { vectors } from "./helpers";

describe("HMAC verifier (shared BE-10 test vectors)", () => {
  it.each(vectors.cases)("$name -> $expected", (testCase) => {
    const { method, path, headers, body } = testCase.request;
    const request = {
      method,
      pathWithQuery: path,
      timestamp: headers["X-Service-Timestamp"],
      actorUserId: headers["X-Actor-User-Id"],
      body: Buffer.from(body, "utf8"),
      signature: headers["X-Service-Signature"],
    };

    expect(canonicalRequest({ ...request, timestamp: request.timestamp ?? "" })).toBe(
      testCase.canonicalString,
    );
    expect(verifyRequest(vectors.secret, request, testCase.verifyAt)).toBe(testCase.expected);
  });

  it("rejects missing headers, malformed timestamps and malformed signatures", () => {
    const base = vectors.cases[0]!;
    const request = {
      method: base.request.method,
      pathWithQuery: base.request.path,
      timestamp: base.request.headers["X-Service-Timestamp"],
      body: Buffer.from(base.request.body, "utf8"),
      signature: base.request.headers["X-Service-Signature"],
    };
    const at = base.verifyAt;

    expect(verifyRequest(vectors.secret, { ...request, signature: undefined }, at)).toBe("invalid");
    expect(verifyRequest(vectors.secret, { ...request, timestamp: undefined }, at)).toBe("invalid");
    expect(verifyRequest(vectors.secret, { ...request, timestamp: "01795000000" }, at)).toBe(
      "invalid",
    );
    expect(verifyRequest(vectors.secret, { ...request, timestamp: "-1" }, at)).toBe("invalid");
    expect(verifyRequest(vectors.secret, { ...request, signature: "v1=abc" }, at)).toBe("invalid");
  });
});
