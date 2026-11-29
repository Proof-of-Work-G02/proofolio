import { apiUrl } from "./url.ts";

describe("apiUrl", () => {
  it("puts every call under /api on the Core Backend", () => {
    expect(apiUrl("/jobs/123")).toBe("http://localhost:8000/api/jobs/123");
  });
});
