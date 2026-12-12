import { Navigate, type RouteObject } from "react-router";
import { Layout } from "./components/Layout.tsx";
import { ProtectedRoute } from "./auth/ProtectedRoute.tsx";
import { JobStatusPage } from "./pages/JobStatusPage.tsx";
import { LoginPage } from "./pages/LoginPage.tsx";
import { NewSitePage } from "./pages/NewSitePage.tsx";
import { NotFoundPage } from "./pages/NotFoundPage.tsx";
import { WebsitePreviewPage } from "./pages/WebsitePreviewPage.tsx";

export const routes: RouteObject[] = [
  {
    element: <Layout />,
    children: [
      // No start page is defined yet; send people to the "create a website" flow.
      { path: "/", element: <Navigate to="/new" replace /> },
      { path: "/login", element: <LoginPage /> },
      {
        element: <ProtectedRoute />,
        children: [
          { path: "/new", element: <NewSitePage /> },
          { path: "/jobs/:jobId", element: <JobStatusPage /> },
          { path: "/websites/:websiteId/preview", element: <WebsitePreviewPage /> },
        ],
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
