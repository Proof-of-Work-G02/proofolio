# Proofolio frontend

The Proofolio web app: React 19, TypeScript (strict), Vite and React Router. Owner: Frontend team.

It talks to one server only, the Core Backend. Application operations use `/api`; authentication uses the root `/auth` routes (HTTP API Contracts §2.1 and §3).

## Run it

You need Node.js 22, at least 22.22 (`node --version`). Node 24 breaks the upload tests. If you use nvm, run `nvm use` here; it reads `.nvmrc`.

The preview page imports the shared renderer from `packages/site-renderer`, so build it once first (and again after it changes):

```sh
(cd packages/site-renderer && npm ci && npm run build)
```

```sh
cd apps/frontend
npm install        # first time, and whenever package.json changes
npm run dev        # http://localhost:5173
npm run dev:mock   # same, but every Core Backend call is answered by mocks (no backend needed)
```

Port 5173 is fixed because the Core Backend only accepts browser calls from `FRONTEND_URL` in the root `.env.example` (`http://localhost:5173`). If something else already uses the port, stop it instead of changing the port.

The app routes are:

| URL                            | Page                                             |
| ------------------------------ | ------------------------------------------------ |
| `/login`                       | Sign in with Google or GitHub (demo in dev only) |
| `/sites`                       | My sites, the start page (protected)             |
| `/new`                         | Create your website (protected)                  |
| `/jobs/:jobId`                 | Job status (protected)                           |
| `/websites/:websiteId/preview` | Website preview (protected)                      |
| anything else                  | Page not found                                   |

`/` redirects to `/sites` (My sites, FE-34). After sign-in without a saved return path, the login page also goes to `/sites`. Use `HOME_PATH` from `src/homePath.ts` rather than hard-coding a landing page.

## Configuration

Copy `.env.example` to `.env.local` (ignored by git) and change it if your backend is not on `http://localhost:8000`.

| Variable                   | Meaning                                                                                                                                                                                                       |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_API_BASE_URL`        | Core Backend origin, for example `http://localhost:8000`. No trailing `/api`: the app adds it. Optional in `npm run dev` (defaults to `http://localhost:8000`), required for `npm run build` output to start. |
| `VITE_AUTH_GOOGLE_ENABLED` | `true` enables **Continue with Google**. Default `false`: the button stays disabled with "Not configured in this environment". Turn it on only where Core has `GOOGLE_OAUTH_CLIENT_ID`/`_SECRET` set.         |
| `VITE_AUTH_GITHUB_ENABLED` | Same for **Continue with GitHub** (`GITHUB_OAUTH_CLIENT_ID`/`_SECRET` in Core).                                                                                                                               |

Only `src/config.ts` reads environment variables. Everywhere else, import `config` from it (or use `apiUrl()` from `src/api/url.ts`). Every `VITE_` variable ends up in the browser, so never put a secret in one.

## Calling the Core Backend

Use the typed client in `src/api`. It covers every operation in `contracts/openapi/core-api.yaml`, and its request and response types come from `@proofolio/contract-types` (generated from `contracts/schemas`), so a contract change shows up as a type error here.

```ts
import { api, isApiError } from "../api/index.ts";

const { templates } = await api.listTemplates();
const job = await api.createJob({ cv: file, templateId: "classic", githubUsername: "alex" });
const status = await api.getJob(job.jobId, { signal }); // poll this

try {
  await api.publishWebsite(websiteId, { slug: "alex-popescu" });
} catch (error) {
  if (isApiError(error, "SLUG_TAKEN")) {
    /* ask for another slug */
  }
}
```

| Method                 | Endpoint                                             |
| ---------------------- | ---------------------------------------------------- |
| `createJob`            | `POST /api/jobs` (multipart)                         |
| `getJob`               | `GET /api/jobs/{jobId}`                              |
| `retryJob`             | `POST /api/jobs/{jobId}/retry`                       |
| `listTemplates`        | `GET /api/templates`                                 |
| `listWebsites`         | `GET /api/websites`                                  |
| `getWebsitePreview`    | `GET /api/websites/{websiteId}/preview`              |
| `publishWebsite`       | `POST /api/websites/{websiteId}/publish`             |
| `updateWebsiteSection` | `PUT /api/websites/{websiteId}/sections/{sectionId}` |
| `unpublishWebsite`     | `POST /api/websites/{websiteId}/unpublish`           |
| `deleteWebsite`        | `DELETE /api/websites/{websiteId}`                   |

- Every call sends the session cookie. POST, PUT and DELETE calls also send `X-CSRF-Token`.
- A non-2xx answer throws `ApiError` with `status`, `code` (from the error-code enum), `message` (safe to show), `requestId`, `details` (422) and `retryAfterSeconds` (429). Branch on `code`, never on `message`. No answer at all throws `NetworkError`. An aborted call rejects with the signal's reason.
- Nothing is retried automatically. `POST /api/jobs` must never be (Communication Standards §6.5).
- **CSRF token:** the shared in-memory `AuthClient` implements `CsrfTokenSource`; its `getToken()` reuses the `csrfToken` from `GET /auth/me`. The standalone `createAuthMeCsrfSource` remains available for focused API-client tests.

### 401: back to sign-in

`AuthProvider` calls `GET /auth/me` on app load and keeps the opaque `user` object and `csrfToken` in memory. Until BE-10 publishes the auth response schema, the frontend expects `{ user: object, csrfToken: string }`. Protected routes show a session-check spinner and send signed-out visitors to `/login`.

**Continue with demo account** calls Core's existing `POST /auth/test-login` endpoint. Core enables it only with `APP_ENV=local` and localhost frontend/callback origins; it creates a generic local session without exercising OAuth. `npm run dev:mock` simulates that endpoint through MSW and does not need Core. The demo button is rendered only by the Vite dev server (`import.meta.env.DEV`) or a mock build (`VITE_USE_MOCKS=true`), never in a production build.

**Continue with Google / GitHub** (FE-36) are plain links to `{VITE_API_BASE_URL}/auth/google/start` and `/auth/github/start` (root `/auth`, not `/api`; HTTP API Contracts §3). Core runs the OAuth flow, sets `pf_session` and redirects back to the frontend. Each button is enabled by its build-time flag (see Configuration); we chose build flags over a "which providers are configured" endpoint because Core has no such endpoint and the contracts don't define one. If a flag is on but Core is missing that provider's keys, `/auth/{provider}/start` answers 503. How to register the OAuth apps: `docs/Setup/OAuth Login Setup.md`.

After OAuth redirects to `/new` (Core's callback still hard-codes that path), `AuthProvider` checks `/auth/me` and `ProtectedRoute` consumes the saved protected destination. Only that sanitized path is held in `sessionStorage` across the full-page redirect; identity and CSRF data are never written to browser storage. Sign out sends `POST /auth/logout` with the `X-CSRF-Token` header.

Any `401` from an `/api` call clears in-memory auth state, remembers the current destination, and sends the user to `/login`. A `401` from `/auth/me` means signed out and does not trigger a redirect loop.

Core still enforces that the test-login endpoint is available only in local mode. A failed OAuth that comes back as `/login?error=...` shows a generic "We couldn't complete sign in" message (the provider's text is never shown).

### Mocks

`src/api/mocks/handlers.ts` holds the [MSW](https://mswjs.io) handlers. `handlers` answer the happy path with the contract examples in `contracts/examples/`, plus `/auth/me` and `/auth/logout`. `scenarioHandlers` holds one named error case per contract status (codes from `contracts/openapi/core-api.yaml` and HTTP API Contracts §6):

| Scenario                | Answer                                               | Endpoints                                                   |
| ----------------------- | ---------------------------------------------------- | ----------------------------------------------------------- |
| `unauthenticated`       | 401 `UNAUTHENTICATED` (and the redirect to `/login`) | every `/api` call                                           |
| `forbidden`             | 403 `FORBIDDEN`                                      | `createJob`, `retryJob`, `publishWebsite`                   |
| `not-found`             | 404 `NOT_FOUND`                                      | `getJob`, `retryJob`, `getWebsitePreview`, `publishWebsite` |
| `slug-taken`            | 409 `SLUG_TAKEN`                                     | `publishWebsite`                                            |
| `slug-taken-once`       | 409 `SLUG_TAKEN` on first publish, then 202          | `publishWebsite`                                            |
| `slug-conflict`         | 409 `SLUG_CONFLICT`                                  | `publishWebsite`                                            |
| `publish-failed`        | 202 then job returns to `PREVIEW_READY` with error   | `publishWebsite`, `getJob`                                  |
| `job-failed-permanent`  | permanent non-retryable `FAILED` job                 | `getJob`                                                    |
| `file-too-large`        | 413 `FILE_TOO_LARGE`                                 | `createJob`                                                 |
| `unsupported-file-type` | 415 `UNSUPPORTED_FILE_TYPE`                          | `createJob`                                                 |
| `validation-error`      | 422 `VALIDATION_ERROR` with `details`                | `createJob` (`githubUsername`), `publishWebsite` (`slug`)   |
| `my-sites-empty`        | no websites (My sites empty state)                   | `listWebsites`                                              |
| `my-sites-all-statuses` | one website per website status                       | `listWebsites`                                              |

**In `npm run dev:mock`**, add `?mock=<scenario>` to any page, for example `http://localhost:5173/new?mock=file-too-large`. Combine with commas (`?mock=slug-taken,forbidden`). The choice is kept for the browser tab while you navigate; `?mock=` with nothing after it goes back to the happy path. The browser console shows the active scenarios. Without a scenario, `POST /api/jobs/{jobId}/retry` answers 409 `JOB_NOT_RETRYABLE`, because the example job is not `FAILED`.

`dev:mock` runs Vite in `mock` mode, which loads `.env.mock` (`VITE_USE_MOCKS=true`). `public/mockServiceWorker.js` is MSW's service worker, generated by `npx msw init public/`; run that again after upgrading `msw` (the `msw.workerDirectory` field in `package.json` keeps it updated on install). A normal `npm run build` leaves both the worker file and the mock code out.

**In tests**, call `setupMockServer()` from `src/test/mockServer.ts` at the top of the file, then `server.use(...scenarioHandlers["slug-taken"])` in a test. Unhandled requests fail the test. For a one-off answer no scenario covers, use `server.use(http.get(...))` with `errorResponse()` from `handlers.ts`.

## Scripts

| Command                   | What it does                                                             |
| ------------------------- | ------------------------------------------------------------------------ |
| `npm run dev`             | Dev server with hot reload                                               |
| `npm run dev:mock`        | Dev server against the MSW mocks instead of the Core Backend             |
| `npm test`                | Vitest + Testing Library, once (`npm run test:watch` to keep it running) |
| `npm run test:storybook`  | Runs every story in Chromium with axe accessibility checks               |
| `npm run test:e2e`        | Runs Playwright end-to-end tests in Chromium against MSW mocks (`e2e/`)  |
| `npm run lint`            | ESLint (with jsx-a11y for accessibility) and a Prettier check            |
| `npm run format`          | Rewrites files with Prettier                                             |
| `npm run typecheck`       | Strict TypeScript check                                                  |
| `npm run build`           | Type check, then a production build in `dist/`                           |
| `npm run storybook`       | Opens the shared component stories at `http://localhost:6006`            |
| `npm run build-storybook` | Builds Storybook for CI validation                                       |
| `npm run preview`         | Serves the `dist/` build locally                                         |

CI (`frontend-ci`) runs `npm ci`, `npm run lint`, `npm test`, `npm run test:storybook`, `npm run test:e2e -- --trace retain-on-failure`, `npm run build` (uploaded as the `frontend-dist` artifact) and `npm run build-storybook`. `npm run test:storybook` launches the stories in Chromium so axe can check their rendered styles. Run the same frontend checks from the repo root with `python scripts/dev.py frontend-test`.

## Deployment (stub)

Hosting is not decided yet (FE-32). For now, `frontend-ci` publishes the compiled SPA bundle (`apps/frontend/dist`) as the `frontend-dist` artifact. Target hosting only needs to serve static files with an SPA fallback to `index.html`, and production builds require `VITE_API_BASE_URL` to be set at build time.

## Folders

```
e2e/          Playwright end-to-end journeys against dev:mock (`FE-32`)
src/
  api/          the typed Core Backend client (FE-22, FE-35); mocks/ has its MSW handlers
  components/   shared, feature-free UI components and the route layout
  features/     one folder per feature: its components, hooks and state
  pages/        one component per route; pages compose features
  test/         test setup and helpers (renderRoute renders the real route table, mockServer the API mock)
  config.ts     the only place that reads environment variables
  routes.tsx    the route table
  main.tsx      entry point
```

Tests sit next to the code they test, named `*.test.ts(x)`.
