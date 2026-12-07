import { isMockScenario, type MockScenario } from "./handlers.ts";

const STORAGE_KEY = "proofolio:mock-scenarios";

/** Reads the scenarios from `?mock=` (and saves them), else from sessionStorage. */
export function selectedScenarios(search: string, storage: Storage): MockScenario[] {
  const param = new URLSearchParams(search).get("mock");
  if (param !== null) storage.setItem(STORAGE_KEY, param);
  const raw = param ?? storage.getItem(STORAGE_KEY) ?? "";
  const names = raw
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);
  const unknown = names.filter((name) => !isMockScenario(name));
  if (unknown.length > 0) {
    console.warn(`[mocks] Unknown scenario(s): ${unknown.join(", ")}`);
  }
  return names.filter(isMockScenario);
}
