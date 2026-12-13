import { render } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { AuthProvider } from "../auth/AuthProvider.tsx";
import { createAuthClient } from "../auth/client.ts";
import { config } from "../config.ts";
import { routes } from "../routes.tsx";

/** Renders the real route table at `path`, the way the browser would. */
export function renderRoute(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createAuthClient({ origin: config.apiOrigin });
  render(
    <AuthProvider client={client}>
      <RouterProvider router={router} />
    </AuthProvider>,
  );
  return router;
}
