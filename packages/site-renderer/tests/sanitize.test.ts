import { describe, expect, it } from "vitest";
import {
  escapeHtml,
  sanitizeDomId,
  sanitizeEmail,
  sanitizeInlineCss,
  sanitizeStylesheetHref,
  sanitizeText,
  sanitizeUrl,
} from "../src";

describe("sanitizeText", () => {
  it("trims valid strings without stripping HTML characters", () => {
    expect(sanitizeText("  Hello <script> & 'world'  ")).toBe("Hello <script> & 'world'");
  });

  it("returns undefined for empty or non-string inputs", () => {
    expect(sanitizeText("")).toBeUndefined();
    expect(sanitizeText("   \t\n  ")).toBeUndefined();
    expect(sanitizeText(null)).toBeUndefined();
    expect(sanitizeText(123)).toBeUndefined();
  });
});

describe("sanitizeUrl", () => {
  it("accepts https and mailto URLs", () => {
    expect(sanitizeUrl("https://github.com/alex-popescu-dev")).toBe(
      "https://github.com/alex-popescu-dev",
    );
    expect(sanitizeUrl("  https://example.com/path?a=1#top  ")).toBe(
      "https://example.com/path?a=1#top",
    );
    expect(sanitizeUrl("mailto:alex@example.com")).toBe("mailto:alex@example.com");
    expect(sanitizeUrl("mailto:alex@example.com?subject=Hello")).toBe(
      "mailto:alex@example.com?subject=Hello",
    );
  });

  it("rejects unsafe protocols, relative paths, control chars, and whitespace", () => {
    expect(sanitizeUrl("javascript:alert(1)")).toBeUndefined();
    expect(sanitizeUrl("JAVASCRIPT:alert(1)")).toBeUndefined();
    expect(sanitizeUrl("java\tscript:alert(1)")).toBeUndefined();
    expect(sanitizeUrl("java\nscript:alert(1)")).toBeUndefined();
    expect(sanitizeUrl("data:text/html,<script>alert(1)</script>")).toBeUndefined();
    expect(sanitizeUrl("vbscript:msgbox(1)")).toBeUndefined();
    expect(sanitizeUrl("http://example.com")).toBeUndefined();
    expect(sanitizeUrl("//evil.example.com")).toBeUndefined();
    expect(sanitizeUrl("/relative/path")).toBeUndefined();
    expect(sanitizeUrl("mailto:not-an-email")).toBeUndefined();
    expect(sanitizeUrl("mailto:<script>@example.com")).toBeUndefined();
    expect(sanitizeUrl("https://example.com/has space")).toBeUndefined();
    expect(sanitizeUrl("https://")).toBeUndefined();
    expect(sanitizeUrl("")).toBeUndefined();
    expect(sanitizeUrl(undefined)).toBeUndefined();
  });
});

describe("sanitizeEmail", () => {
  it("validates clean email addresses and rejects angle brackets or control chars", () => {
    expect(sanitizeEmail("alex@example.com")).toBe("alex@example.com");
    expect(sanitizeEmail("alex@a.b.c")).toBe("alex@a.b.c");
    expect(sanitizeEmail("alex@example.com\nBcc:evil@example.com")).toBeUndefined();
    expect(sanitizeEmail("<alex>@example.com")).toBeUndefined();
    expect(sanitizeEmail("not-an-email")).toBeUndefined();
    expect(sanitizeEmail("alex@a..b")).toBeUndefined();
    expect(sanitizeEmail("alex@.com")).toBeUndefined();
    expect(sanitizeEmail("alex@example.")).toBeUndefined();
    expect(sanitizeEmail("alex@b@c.com")).toBeUndefined();
    expect(sanitizeEmail(`!@!.${"!".repeat(500)}`)).toBeUndefined();
  });
});

describe("sanitizeDomId", () => {
  it("keeps schema-valid ids and sanitizes untrusted ids", () => {
    expect(sanitizeDomId("hero")).toBe("hero");
    expect(sanitizeDomId("my-section-2")).toBe("my-section-2");
    expect(sanitizeDomId('hero" onmouseover="alert(1)')).toBe("hero-onmouseover-alert-1");
    expect(sanitizeDomId("!!!", "custom-fallback")).toBe("custom-fallback");
    expect(sanitizeDomId("-".repeat(500), "fallback-id")).toBe("fallback-id");
    expect(sanitizeDomId(`${"a".repeat(60)}-${"-".repeat(10)}`)).toBe("a".repeat(60));
  });
});

describe("escapeHtml / sanitizeInlineCss / sanitizeStylesheetHref", () => {
  it("escapes HTML special characters", () => {
    expect(escapeHtml(`<script>"a" & 'b'</script>`)).toBe(
      "&lt;script&gt;&quot;a&quot; &amp; &#39;b&#39;&lt;/script&gt;",
    );
  });

  it("neutralizes closing style tags inside inline CSS", () => {
    expect(sanitizeInlineCss("body{}</style><script>alert(1)</script>")).toBe(
      "body{}<\\/style><script>alert(1)</script>",
    );
    expect(sanitizeInlineCss("body{}</STYLE >")).toBe("body{}<\\/style >");
  });

  it("restricts external stylesheet href to safe relative css or https", () => {
    expect(sanitizeStylesheetHref("assets/style.css")).toBe("assets/style.css");
    expect(sanitizeStylesheetHref("https://cdn.example.com/theme.css")).toBe(
      "https://cdn.example.com/theme.css",
    );
    expect(sanitizeStylesheetHref("javascript:alert(1)")).toBe("assets/style.css");
    expect(sanitizeStylesheetHref("../secret.css")).toBe("assets/style.css");
    expect(sanitizeStylesheetHref("assets/../secret.css")).toBe("assets/style.css");
    expect(sanitizeStylesheetHref("assets//style.css")).toBe("assets/style.css");
    expect(sanitizeStylesheetHref("/etc/passwd")).toBe("assets/style.css");
  });
});
