import { describe, expect, it } from "vitest";
import { formatDateRange, formatPartialDate } from "../src";

describe("formatPartialDate", () => {
  it("preserves precision for YYYY, YYYY-MM, and YYYY-MM-DD", () => {
    expect(formatPartialDate("2024")).toBe("2024");
    expect(formatPartialDate("2026-07")).toBe("Jul 2026");
    expect(formatPartialDate("2026-12-01")).toBe("Dec 1, 2026");
    expect(formatPartialDate("2026-01-25")).toBe("Jan 25, 2026");
  });

  it("falls back safely on non-matching strings without inventing parts", () => {
    expect(formatPartialDate("2026-13")).toBe("2026-13");
    expect(formatPartialDate("Spring 2025")).toBe("Spring 2025");
  });
});

describe("formatDateRange", () => {
  it("formats start and end ranges deterministically", () => {
    expect(formatDateRange("2026-07", "2026-09", false)).toBe("Jul 2026 – Sep 2026");
    expect(formatDateRange("2024", "2027")).toBe("2024 – 2027");
  });

  it("only emits Present when isCurrent is explicitly true", () => {
    expect(formatDateRange("2025-01", undefined, true)).toBe("Jan 2025 – Present");
    expect(formatDateRange("2025-01", undefined, false)).toBe("Jan 2025");
    expect(formatDateRange("2025-01")).toBe("Jan 2025");
  });

  it("handles missing startDate or both dates omitted", () => {
    expect(formatDateRange(undefined, "2025")).toBe("2025");
    expect(formatDateRange(undefined, undefined)).toBeUndefined();
  });
});
