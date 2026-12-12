import { RETURN_TO_KEY, safeReturnPath, saveReturnPath, takeReturnPath } from "./returnTo.ts";

beforeEach(() => {
  sessionStorage.clear();
});

describe("return path handling", () => {
  it("preserves internal paths including query and hash across the OAuth round trip", () => {
    saveReturnPath("/new?step=2#sources");
    expect(takeReturnPath()).toBe("/new?step=2#sources");
    expect(sessionStorage.getItem(RETURN_TO_KEY)).toBeNull();
  });

  it("rejects external destinations and the login route", () => {
    expect(safeReturnPath("//example.com")).toBeNull();
    expect(safeReturnPath("https://example.com")).toBeNull();
    expect(safeReturnPath("/login?error=denied")).toBeNull();
  });
});
