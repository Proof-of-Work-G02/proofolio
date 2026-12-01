# Proofolio frontend

The Proofolio web app: React 19, TypeScript (strict), Vite and React Router. Owner: Frontend team.

It talks to one server only, the Core Backend, and only under `/api` (HTTP API Contracts §2.1 and §3).

## Run it

You need Node.js 22.22 or newer (`node --version`). If you use nvm, run `nvm use` here; it reads `.nvmrc`.

```sh
cd apps/frontend
npm install        # first time, and whenever package.json changes
npm run dev        # http://localhost:5173
```

Port 5173 is fixed because the Core Backend only accepts browser calls from `FRONTEND_URL` in the root `.env.example` (`http://localhost:5173`). If something else already uses the port, stop it instead of changing the port.

The pages so far are empty placeholders:

| URL                            | Page                |
| ------------------------------ | ------------------- |
| `/login`                       | Sign in             |
| `/new`                         | Create your website |
| `/jobs/:jobId`                 | Job status          |
| `/websites/:websiteId/preview` | Website preview     |
| anything else                  | Page not found      |

`/` redirects to `/new` until there is a start page.

## Configuration

Copy `.env.example` to `.env.local` (ignored by git) and change it if your backend is not on `http://localhost:8000`.

| Variable            | Meaning                                                                                                                                                                                                       |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `VITE_API_BASE_URL` | Core Backend origin, for example `http://localhost:8000`. No trailing `/api`: the app adds it. Optional in `npm run dev` (defaults to `http://localhost:8000`), required for `npm run build` output to start. |

Only `src/config.ts` reads environment variables. Everywhere else, import `config` from it (or use `apiUrl()` from `src/api/url.ts`). Every `VITE_` variable ends up in the browser, so never put a secret in one.

## Scripts

| Command                   | What it does                                                             |
| ------------------------- | ------------------------------------------------------------------------ |
| `npm run dev`             | Dev server with hot reload                                               |
| `npm test`                | Vitest + Testing Library, once (`npm run test:watch` to keep it running) |
| `npm run test:storybook`  | Runs every story in Chromium with axe accessibility checks               |
| `npm run lint`            | ESLint (with jsx-a11y for accessibility) and a Prettier check            |
| `npm run format`          | Rewrites files with Prettier                                             |
| `npm run typecheck`       | Strict TypeScript check                                                  |
| `npm run build`           | Type check, then a production build in `dist/`                           |
| `npm run storybook`       | Opens the shared component stories at `http://localhost:6006`            |
| `npm run build-storybook` | Builds Storybook for CI validation                                       |
| `npm run preview`         | Serves the `dist/` build locally                                         |

CI (`frontend-ci`) runs `npm ci`, `npm run lint`, `npm test`, `npm run test:storybook`, `npm run build` and `npm run build-storybook`. `npm run test:storybook` launches the stories in Chromium so axe can check their rendered styles. Run the same frontend checks from the repo root with `python scripts/dev.py frontend-test`.

## Folders

```
src/
  api/          calls to the Core Backend (the typed client comes in FE-22)
  components/   shared, feature-free UI components and the route layout
  features/     one folder per feature: its components, hooks and state
  pages/        one component per route; pages compose features
  test/         test setup and helpers (renderRoute renders the real route table)
  config.ts     the only place that reads environment variables
  routes.tsx    the route table
  main.tsx      entry point
```

Tests sit next to the code they test, named `*.test.ts(x)`.
