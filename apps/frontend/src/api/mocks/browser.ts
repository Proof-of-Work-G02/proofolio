/**
 * MSW browser worker for `npm run dev:mock`. Only main.tsx imports this, and only when
 * config.useMocks is true, so it never ships in a normal build.
 *
 * Pick error cases with `?mock=<scenario>[,<scenario>]` on any page, for example
 * `/new?mock=file-too-large`. The choice is kept in sessionStorage across navigation;
 * `?mock=` (empty) goes back to the happy path. Scenarios are listed in handlers.ts.
 */
import { setupWorker } from "msw/browser";
import { config } from "../../config.ts";
import { handlers, scenarioHandlers } from "./handlers.ts";
import { selectedScenarios } from "./selectedScenarios.ts";

export async function startMockWorker(): Promise<void> {
  const scenarios = selectedScenarios(window.location.search, window.sessionStorage);
  // Scenario handlers go first, so they win over the happy path.
  const worker = setupWorker(...scenarios.flatMap((name) => scenarioHandlers[name]), ...handlers);
  await worker.start({
    // Let Vite's own requests (modules, assets, HMR) through; flag missing API mocks.
    onUnhandledFrame: ({ frame, defaults }) => {
      const url = frame.protocol === "http" ? (frame.data as { request: Request }).request.url : "";
      if (url.startsWith(config.apiOrigin)) defaults.warn();
    },
  });
  console.info(
    `[mocks] Core Backend is mocked. Scenarios: ${scenarios.join(", ") || "none (happy path)"}`,
  );
}
