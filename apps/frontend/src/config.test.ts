import { parseApiOrigin } from "./config.ts";

describe("parseApiOrigin", () => {
  it("accepts an origin and drops a trailing slash", () => {
    expect(parseApiOrigin("https://api.example.com/", false)).toBe("https://api.example.com");
  });

  it("falls back to the local backend in development", () => {
    expect(parseApiOrigin(undefined, true)).toBe("http://localhost:8000");
  });

  it("requires the variable in production builds", () => {
    expect(() => parseApiOrigin(undefined, false)).toThrow(/not set/);
  });

  it("rejects a path, because /api is added by the app", () => {
    expect(() => parseApiOrigin("http://localhost:8000/api", false)).toThrow(/origin only/);
  });

  it("rejects other protocols", () => {
    expect(() => parseApiOrigin("ftp://localhost", false)).toThrow(/http or https/);
  });
});
