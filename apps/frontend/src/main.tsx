import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import { setOnUnauthenticated } from "./api/index.ts";
import { createLoginRedirect } from "./api/loginRedirect.ts";
import { AuthProvider } from "./auth/AuthProvider.tsx";
import { notifySessionExpired } from "./auth/sessionEvents.ts";
import { useMocks } from "./config.ts";
import "./styles/tokens.css";
import "./styles/components.css";
import { routes } from "./routes.tsx";

const root = document.getElementById("root");
if (!root) {
  throw new Error("Missing #root element in index.html");
}

if (useMocks) {
  // Only in `npm run dev:mock`. A normal build drops this branch and the worker with it.
  const { startMockWorker } = await import("./api/mocks/browser.ts");
  await startMockWorker();
}

const router = createBrowserRouter(routes);
const redirectToLogin = createLoginRedirect(router);
setOnUnauthenticated(() => {
  notifySessionExpired();
  redirectToLogin();
});

createRoot(root).render(
  <StrictMode>
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  </StrictMode>,
);
