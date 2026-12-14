import { setupServer } from "msw/node";
import { handlers, resetMockAuthState, resetMockJobState } from "../api/mocks/handlers.ts";

/**
 * Core Backend mock for tests that make API calls. Call `setupMockServer()` at the top of a test
 * file; it starts MSW before the tests, resets per-test overrides and fails on any request no
 * handler covers. Not in setup.ts, because the Storybook browser tests share that file.
 */
export const server = setupServer(...handlers);

export function setupMockServer() {
  beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
  afterEach(() => {
    server.resetHandlers();
    server.events.removeAllListeners();
    resetMockAuthState();
    resetMockJobState();
  });
  afterAll(() => server.close());
}
