const CONTROL_CHAR_MAX = 0x1f;
const DEL_CHAR = 0x7f;
const HYPHEN_CODE = 45;
const MAX_EMAIL_LENGTH = 320;
const DOM_ID_PATTERN = /^[a-z0-9][a-z0-9-]{0,63}$/;
const SAFE_CSS_CHARS_PATTERN = /^[A-Za-z0-9._/-]+$/;

function hasControlChars(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    if (code <= CONTROL_CHAR_MAX || code === DEL_CHAR) {
      return true;
    }
  }
  return false;
}

/** Trims leading and trailing ASCII hyphens (`-`) in linear time without regex backtracking. */
export function trimHyphens(value: string): string {
  let start = 0;
  let end = value.length;
  while (start < end && value.charCodeAt(start) === HYPHEN_CODE) {
    start += 1;
  }
  while (end > start && value.charCodeAt(end - 1) === HYPHEN_CODE) {
    end -= 1;
  }
  return start === 0 && end === value.length ? value : value.slice(start, end);
}

function normalizeDomId(raw: string): string {
  const collapsed = raw.toLowerCase().replace(/[^a-z0-9-]+/g, "-");
  const trimmed = trimHyphens(collapsed);
  if (trimmed.length <= 64) {
    return trimmed;
  }
  return trimHyphens(trimmed.slice(0, 64));
}

function isSafeRelativeCssPath(value: string): boolean {
  if (
    value.length === 0 ||
    value.startsWith("/") ||
    !value.endsWith(".css") ||
    !SAFE_CSS_CHARS_PATTERN.test(value)
  ) {
    return false;
  }
  const segments = value.split("/");
  const lastSegment = segments[segments.length - 1];
  if (!lastSegment || lastSegment.length <= 4) {
    return false;
  }
  return segments.every((segment) => segment.length > 0 && segment !== "." && segment !== "..");
}

/**
 * Normalizes untrusted plain text without stripping characters so React can escape HTML entities
 * verbatim. Returns `undefined` when the value is not a non-empty string.
 */
export function sanitizeText(value: unknown): string | undefined {
  if (typeof value !== "string") {
    return undefined;
  }
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : undefined;
}

/** Validates an email address as plain text (no whitespace, control characters, or angle brackets). */
export function sanitizeEmail(value: unknown): string | undefined {
  if (typeof value !== "string" || hasControlChars(value)) {
    return undefined;
  }
  const trimmed = value.trim();
  if (
    trimmed.length === 0 ||
    trimmed.length > MAX_EMAIL_LENGTH ||
    /\s/.test(trimmed) ||
    trimmed.includes("<") ||
    trimmed.includes(">")
  ) {
    return undefined;
  }

  const atIndex = trimmed.indexOf("@");
  if (atIndex <= 0 || atIndex !== trimmed.lastIndexOf("@")) {
    return undefined;
  }

  const domain = trimmed.slice(atIndex + 1);
  const dotIndex = domain.indexOf(".");
  if (dotIndex <= 0 || domain.endsWith(".") || domain.includes("..")) {
    return undefined;
  }

  return trimmed;
}

/**
 * Allows only `https:` URLs (with a non-empty host) and `mailto:` addresses.
 * Rejects `javascript:`, `data:`, `vbscript:`, `http:`, protocol-relative URLs,
 * whitespace, and ASCII control characters.
 */
export function sanitizeUrl(value: unknown): string | undefined {
  if (typeof value !== "string" || hasControlChars(value)) {
    return undefined;
  }
  const trimmed = value.trim();
  if (trimmed.length === 0 || /\s/.test(trimmed) || trimmed.startsWith("//")) {
    return undefined;
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return undefined;
  }

  if (parsed.protocol === "https:") {
    if (parsed.hostname.length === 0) {
      return undefined;
    }
    return parsed.href;
  }

  if (parsed.protocol === "mailto:") {
    if (!sanitizeEmail(parsed.pathname)) {
      return undefined;
    }
    return parsed.href;
  }

  return undefined;
}

/** Produces a safe section DOM id conforming to `^[a-z0-9][a-z0-9-]{0,63}$`. */
export function sanitizeDomId(value: unknown, fallback = "section"): string {
  if (typeof value === "string" && DOM_ID_PATTERN.test(value)) {
    return value;
  }

  const normalized = normalizeDomId(typeof value === "string" ? value : "");
  if (DOM_ID_PATTERN.test(normalized)) {
    return normalized;
  }

  const safeFallback = normalizeDomId(fallback);
  return DOM_ID_PATTERN.test(safeFallback) ? safeFallback : "section";
}

/** Escapes HTML special characters for document-level plain-text interpolation (`<title>`, attributes). */
export function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

/** Prevents `</style>` tag breakout when CSS is embedded inside an inline `<style>` block. */
export function sanitizeInlineCss(css: string): string {
  return css.replace(/<\/style/gi, "<\\/style");
}

/** Validates an external stylesheet link path so only safe relative CSS paths or `https:` URLs are emitted. */
export function sanitizeStylesheetHref(href: string): string {
  if (hasControlChars(href)) {
    return "assets/style.css";
  }
  const trimmed = href.trim();
  if (isSafeRelativeCssPath(trimmed)) {
    return trimmed;
  }
  const safeHttps = sanitizeUrl(trimmed);
  if (safeHttps?.startsWith("https://")) {
    return safeHttps;
  }
  return "assets/style.css";
}
