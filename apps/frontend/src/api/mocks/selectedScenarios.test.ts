import { selectedScenarios } from "./selectedScenarios.ts";

describe("selectedScenarios (dev:mock ?mock= switch)", () => {
  beforeEach(() => sessionStorage.clear());

  it("reads a comma-separated list and remembers it", () => {
    expect(selectedScenarios("?mock=slug-taken,file-too-large", sessionStorage)).toEqual([
      "slug-taken",
      "file-too-large",
    ]);
    expect(selectedScenarios("", sessionStorage)).toEqual(["slug-taken", "file-too-large"]);
  });

  it("clears the choice with an empty ?mock=", () => {
    selectedScenarios("?mock=forbidden", sessionStorage);
    expect(selectedScenarios("?mock=", sessionStorage)).toEqual([]);
    expect(selectedScenarios("", sessionStorage)).toEqual([]);
  });

  it("ignores unknown names with a warning", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    expect(selectedScenarios("?mock=nope,not-found", sessionStorage)).toEqual(["not-found"]);
    expect(warn).toHaveBeenCalledWith(expect.stringContaining("nope"));
    warn.mockRestore();
  });
});
