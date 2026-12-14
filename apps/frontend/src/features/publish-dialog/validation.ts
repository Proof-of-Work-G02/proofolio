import { isApiError, NetworkError } from "../../api/index.ts";

export const PUBLIC_DOMAIN = "ourdomain.com";
export const MAX_SLUG_LENGTH = 63;

/** Linear character-class check (no backtracking) matching contracts/schemas/common/fields.schema.json#/$defs/slug. */
const SLUG_CHARS = /^[a-z0-9-]+$/;

/**
 * Validates the subdomain slug locally (FE-31): lowercase letters, digits and hyphens,
 * max 63 characters, no leading or trailing hyphen. Reserved names (`www`, `api`, `admin`, `app`)
 * are intentionally left to the server (`422 VALIDATION_ERROR`).
 */
export function validateSlug(value: string): string | undefined {
  if (value === "") return "Enter an address for your site.";
  if (value.length > MAX_SLUG_LENGTH) return `Use at most ${MAX_SLUG_LENGTH} characters.`;
  if (!SLUG_CHARS.test(value)) return "Use only lowercase letters, digits and hyphens.";
  if (value.startsWith("-") || value.endsWith("-")) {
    return "The address can't start or end with a hyphen.";
  }
  return undefined;
}

/** Live domain preview line shown below the slug field (`<slug>.ourdomain.com`). */
export function formatSitePreview(slug: string): string {
  return `${slug || "your-name"}.${PUBLIC_DOMAIN}`;
}

export interface PublishBannerError {
  message: string;
  requestId: string | null;
  canRetry: boolean;
}

export interface MappedPublishError {
  fieldError: string | null;
  bannerError: PublishBannerError | null;
}

/** Maps a failed POST /api/websites/{websiteId}/publish response to field and banner errors (HTTP API Contracts §3.4, §6). */
export function mapPublishError(error: unknown): MappedPublishError {
  if (isApiError(error, "SLUG_TAKEN")) {
    return {
      fieldError: "Address already taken. Try another one.",
      bannerError: null,
    };
  }

  if (isApiError(error, "SLUG_CONFLICT")) {
    return {
      fieldError: null,
      bannerError: {
        message:
          "This website is already published under another address. You can't change its address in this version.",
        requestId: error.requestId,
        canRetry: false,
      },
    };
  }

  if (isApiError(error, "VALIDATION_ERROR")) {
    if (error.details.length === 0) {
      return { fieldError: error.message, bannerError: null };
    }
    const slugDetail = error.details.find((detail) => detail.field === "slug");
    if (slugDetail) {
      const other = error.details
        .filter((detail) => detail.field !== "slug")
        .map((detail) => detail.message);
      return {
        fieldError: slugDetail.message,
        bannerError:
          other.length > 0
            ? { message: other.join(" "), requestId: error.requestId, canRetry: false }
            : null,
      };
    }
    if (error.details.length === 1 && error.details[0]) {
      return { fieldError: error.details[0].message, bannerError: null };
    }
    return {
      fieldError: null,
      bannerError: {
        message: error.details.map((detail) => detail.message).join(" "),
        requestId: error.requestId,
        canRetry: false,
      },
    };
  }

  if (isApiError(error, "FORBIDDEN")) {
    return {
      fieldError: null,
      bannerError: {
        message: "You don't have permission to publish this website.",
        requestId: error.requestId,
        canRetry: false,
      },
    };
  }

  if (isApiError(error, "NOT_FOUND")) {
    return {
      fieldError: null,
      bannerError: {
        message: "We couldn't find this website.",
        requestId: error.requestId,
        canRetry: false,
      },
    };
  }

  if (isApiError(error, "UNAUTHENTICATED")) {
    return {
      fieldError: null,
      bannerError: {
        message: error.message,
        requestId: error.requestId,
        canRetry: false,
      },
    };
  }

  if (isApiError(error, "NOT_READY")) {
    return {
      fieldError: null,
      bannerError: {
        message: "This website isn't ready to publish right now. Wait a moment and try again.",
        requestId: error.requestId,
        canRetry: true,
      },
    };
  }

  if (isApiError(error, "RATE_LIMITED")) {
    const wait =
      error.retryAfterSeconds !== null ? ` Try again in ${error.retryAfterSeconds} seconds.` : "";
    return {
      fieldError: null,
      bannerError: {
        message: error.message + wait,
        requestId: error.requestId,
        canRetry: true,
      },
    };
  }

  if (isApiError(error)) {
    if (error.status >= 500) {
      return {
        fieldError: null,
        bannerError: {
          message: "We couldn't start publishing right now. Please try again.",
          requestId: error.requestId,
          canRetry: true,
        },
      };
    }
    return {
      fieldError: null,
      bannerError: {
        message: error.message,
        requestId: error.requestId,
        canRetry: true,
      },
    };
  }

  if (error instanceof NetworkError) {
    return {
      fieldError: null,
      bannerError: {
        message: error.message,
        requestId: null,
        canRetry: true,
      },
    };
  }

  return {
    fieldError: null,
    bannerError: {
      message: "Something went wrong while publishing. Please try again.",
      requestId: null,
      canRetry: true,
    },
  };
}
