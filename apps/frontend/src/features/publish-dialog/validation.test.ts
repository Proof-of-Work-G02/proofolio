import { ApiError, NetworkError } from "../../api/index.ts";
import {
  formatSitePreview,
  MAX_SLUG_LENGTH,
  mapPublishError,
  PUBLIC_DOMAIN,
  validateSlug,
} from "./validation.ts";

function apiError(status: number, code: ApiError["code"], extra: Partial<ApiError> = {}) {
  return new ApiError({
    status,
    code,
    message: extra.message ?? "Server error.",
    requestId: extra.requestId === undefined ? "req-1" : extra.requestId,
    details: extra.details ?? [],
    retryAfterSeconds: extra.retryAfterSeconds ?? null,
  });
}

describe("validateSlug", () => {
  it("accepts valid lowercase slugs up to 63 characters", () => {
    expect(validateSlug("a")).toBeUndefined();
    expect(validateSlug("1")).toBeUndefined();
    expect(validateSlug("alex-popescu")).toBeUndefined();
    expect(validateSlug("a-1-b-2")).toBeUndefined();
    expect(validateSlug("a".repeat(MAX_SLUG_LENGTH))).toBeUndefined();
  });

  it("rejects empty values and values over 63 characters", () => {
    expect(validateSlug("")).toBe("Enter an address for your site.");
    expect(validateSlug("a".repeat(MAX_SLUG_LENGTH + 1))).toBe("Use at most 63 characters.");
  });

  it.each(["Alex", "ALEX-1", "alex_1", "alex 1", "alex.1", "alex!", "alex/site"])(
    "rejects non-slug characters in %j",
    (input) => {
      expect(validateSlug(input)).toBe("Use only lowercase letters, digits and hyphens.");
    },
  );

  it.each(["-alex", "alex-", "-", "--"])("rejects leading or trailing hyphens in %j", (input) => {
    expect(validateSlug(input)).toBe("The address can't start or end with a hyphen.");
  });

  it.each(["www", "api", "admin", "app"])(
    "leaves reserved name %j for the server to reject",
    (reserved) => {
      expect(validateSlug(reserved)).toBeUndefined();
    },
  );
});

describe("formatSitePreview", () => {
  it("shows a placeholder domain before a slug is typed", () => {
    expect(formatSitePreview("")).toBe(`your-name.${PUBLIC_DOMAIN}`);
  });

  it("appends the public domain to the typed slug", () => {
    expect(formatSitePreview("alex-popescu")).toBe(`alex-popescu.${PUBLIC_DOMAIN}`);
  });
});

describe("mapPublishError", () => {
  it("maps 409 SLUG_TAKEN to a field error", () => {
    expect(
      mapPublishError(
        apiError(409, "SLUG_TAKEN", { message: "The requested subdomain is unavailable." }),
      ),
    ).toEqual({
      fieldError: "Address already taken. Try another one.",
      bannerError: null,
    });
  });

  it("maps 409 SLUG_CONFLICT to a non-retryable banner explaining the existing address", () => {
    expect(mapPublishError(apiError(409, "SLUG_CONFLICT"))).toEqual({
      fieldError: null,
      bannerError: {
        message:
          "This website is already published under another address. You can't change its address in this version.",
        requestId: "req-1",
        canRetry: false,
      },
    });
  });

  it("maps 422 VALIDATION_ERROR details onto the slug field", () => {
    const slugDetail = apiError(422, "VALIDATION_ERROR", {
      details: [{ field: "slug", message: "That name is reserved." }],
    });
    expect(mapPublishError(slugDetail)).toEqual({
      fieldError: "That name is reserved.",
      bannerError: null,
    });

    const singleOtherDetail = apiError(422, "VALIDATION_ERROR", {
      details: [{ field: "websiteId", message: "Slug cannot be reserved." }],
    });
    expect(mapPublishError(singleOtherDetail)).toEqual({
      fieldError: "Slug cannot be reserved.",
      bannerError: null,
    });

    const mixedDetails = apiError(422, "VALIDATION_ERROR", {
      details: [
        { field: "slug", message: "Invalid slug." },
        { field: "extra", message: "Unexpected field." },
      ],
    });
    expect(mapPublishError(mixedDetails)).toEqual({
      fieldError: "Invalid slug.",
      bannerError: { message: "Unexpected field.", requestId: "req-1", canRetry: false },
    });

    const multipleOtherDetails = apiError(422, "VALIDATION_ERROR", {
      details: [
        { field: "first", message: "Problem one." },
        { field: "second", message: "Problem two." },
      ],
    });
    expect(mapPublishError(multipleOtherDetails)).toEqual({
      fieldError: null,
      bannerError: { message: "Problem one. Problem two.", requestId: "req-1", canRetry: false },
    });

    const noDetails = apiError(422, "VALIDATION_ERROR", {
      message: "Reserved names like www are not allowed.",
    });
    expect(mapPublishError(noDetails)).toEqual({
      fieldError: "Reserved names like www are not allowed.",
      bannerError: null,
    });
  });

  it("maps 401, 403 and 404 to non-retryable banners", () => {
    expect(mapPublishError(apiError(403, "FORBIDDEN"))).toEqual({
      fieldError: null,
      bannerError: {
        message: "You don't have permission to publish this website.",
        requestId: "req-1",
        canRetry: false,
      },
    });
    expect(mapPublishError(apiError(404, "NOT_FOUND"))).toEqual({
      fieldError: null,
      bannerError: {
        message: "We couldn't find this website.",
        requestId: "req-1",
        canRetry: false,
      },
    });
    expect(
      mapPublishError(apiError(401, "UNAUTHENTICATED", { message: "Sign in again." })),
    ).toEqual({
      fieldError: null,
      bannerError: {
        message: "Sign in again.",
        requestId: "req-1",
        canRetry: false,
      },
    });
  });

  it("maps 429, 5xx, other ApiErrors, NetworkError and unknown errors as retryable", () => {
    expect(
      mapPublishError(
        apiError(429, "RATE_LIMITED", { message: "Too many requests.", retryAfterSeconds: 20 }),
      ),
    ).toEqual({
      fieldError: null,
      bannerError: {
        message: "Too many requests. Try again in 20 seconds.",
        requestId: "req-1",
        canRetry: true,
      },
    });

    expect(mapPublishError(apiError(500, "INTERNAL_ERROR"))).toEqual({
      fieldError: null,
      bannerError: {
        message: "We couldn't start publishing right now. Please try again.",
        requestId: "req-1",
        canRetry: true,
      },
    });

    expect(mapPublishError(apiError(503, "SERVICE_UNAVAILABLE")).bannerError?.canRetry).toBe(true);

    expect(mapPublishError(apiError(409, "NOT_READY"))).toEqual({
      fieldError: null,
      bannerError: {
        message: "This website isn't ready to publish right now. Wait a moment and try again.",
        requestId: "req-1",
        canRetry: true,
      },
    });

    expect(
      mapPublishError(apiError(400, "BAD_REQUEST", { message: "Malformed request." })),
    ).toEqual({
      fieldError: null,
      bannerError: {
        message: "Malformed request.",
        requestId: "req-1",
        canRetry: true,
      },
    });

    expect(mapPublishError(new NetworkError(new TypeError("offline")))).toEqual({
      fieldError: null,
      bannerError: {
        message: "Could not reach the server. Check your connection and try again.",
        requestId: null,
        canRetry: true,
      },
    });

    expect(mapPublishError("boom")).toEqual({
      fieldError: null,
      bannerError: {
        message: "Something went wrong while publishing. Please try again.",
        requestId: null,
        canRetry: true,
      },
    });
  });
});
