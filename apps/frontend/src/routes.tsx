import { Navigate, type RouteObject } from "react-router";
import { Layout } from "./components/Layout.tsx";
import { ProtectedRoute } from "./auth/ProtectedRoute.tsx";
import { JobStatusPage } from "./pages/JobStatusPage.tsx";
import { LoginPage } from "./pages/LoginPage.tsx";
import { MySitesPage } from "./pages/MySitesPage.tsx";
import { NewSitePage } from "./pages/NewSitePage.tsx";
import { NotFoundPage } from "./pages/NotFoundPage.tsx";
import { WebsitePreviewPage } from "./pages/WebsitePreviewPage.tsx";
import { HOME_PATH } from "./homePath.ts";

export const routes: RouteObject[] = [
  {
    element: <Layout />,
    children: [
      // My sites is the start page (FE-34, decision D3).
      { path: "/", element: <Navigate to={HOME_PATH} replace /> },
      { path: "/login", element: <LoginPage /> },
      {
        element: <ProtectedRoute />,
        children: [
          { path: HOME_PATH, element: <MySitesPage /> },
          { path: "/new", element: <NewSitePage /> },
          { path: "/jobs/:jobId", element: <JobStatusPage /> },
          { path: "/websites/:websiteId/preview", element: <WebsitePreviewPage /> },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
