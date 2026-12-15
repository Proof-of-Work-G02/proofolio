# OAuth Login Setup (Google and GitHub)

How to register the Google and GitHub OAuth apps and turn on the login buttons (FE-36), so a teammate can reproduce it locally and later in production. No real client id or secret is ever committed: they go in your own `.env` (local) or in Secrets Manager (production, KAN-10).

The flow is the one in HTTP API Contracts §3: the frontend navigates the browser to `/auth/{provider}/start` on the Core origin, Core sends the user to the provider, the provider calls back `/auth/{provider}/callback` on Core, and Core sets the `pf_session` cookie and redirects to `FRONTEND_URL`. Core stores no provider token (Core Backend Service §2).

## 1. Callback URLs

Core builds the callback from `OAUTH_REDIRECT_BASE_URL` (root `.env.example`):

| Environment | `OAUTH_REDIRECT_BASE_URL` | Google callback | GitHub callback |
| --- | --- | --- | --- |
| Local | `http://localhost:8000` | `http://localhost:8000/auth/google/callback` | `http://localhost:8000/auth/github/callback` |
| Production | the Core origin, once the domain exists (KAN-10) | `<origin>/auth/google/callback` | `<origin>/auth/github/callback` |

Register exactly these URLs; the provider rejects any other `redirect_uri`.

## 2. Register the Google OAuth client

1. In Google Cloud Console, create (or pick) a project, then open **APIs & Services → OAuth consent screen**. Choose **External**, fill in the app name and support email, and add only the scopes `openid`, `email` and `profile`. While the app is in testing, add each teammate's Google account as a test user.
2. Open **APIs & Services → Credentials → Create credentials → OAuth client ID**, type **Web application**.
3. Under **Authorized redirect URIs**, add the Google callback for each environment from §1. Google accepts several, so one client can cover local and production.
4. Copy the client id and secret into Core's environment (§4).

## 3. Register the GitHub OAuth App

1. In GitHub, open **Settings → Developer settings → OAuth Apps → New OAuth App** (under the organization's settings for a shared app).
2. **Homepage URL:** the frontend URL (`http://localhost:5173` locally). **Authorization callback URL:** the GitHub callback from §1.
3. Register a separate OAuth App per environment (local, production), each with its own callback URL.
4. Generate a client secret and copy the client id and secret into Core's environment (§4).

Core asks GitHub only for `read:user user:email`. Never add a repository scope: GitHub analysis uses the server-side `GITHUB_TOKEN` (HTTP API Contracts §5.1), not the user's login.

## 4. Configure Core and the frontend

Core Backend (root `.env`, copied from `.env.example`; production values in Secrets Manager):

```sh
GOOGLE_OAUTH_CLIENT_ID=...
GOOGLE_OAUTH_CLIENT_SECRET=...
GITHUB_OAUTH_CLIENT_ID=...
GITHUB_OAUTH_CLIENT_SECRET=...
OAUTH_REDIRECT_BASE_URL=http://localhost:8000
FRONTEND_URL=http://localhost:5173
```

A provider with an empty id or secret answers `503 SERVICE_UNAVAILABLE` on `/auth/{provider}/start`.

Frontend (`apps/frontend/.env.local`, or the build environment in CI/production). Turn a button on only where Core has that provider's keys:

```sh
VITE_AUTH_GOOGLE_ENABLED=true
VITE_AUTH_GITHUB_ENABLED=true
```

Unset or `false` keeps the button disabled with "Not configured in this environment". These flags are read at build time, so rebuild (or restart `npm run dev`) after changing them. They are not secrets.

The **Continue with demo account** button (Core's local-only `POST /auth/test-login`) appears only in `npm run dev` and `npm run dev:mock`, never in a production build.

## 5. Check it

1. Start Core and the frontend (`npm run dev` in `apps/frontend`).
2. Open `http://localhost:5173/login`, click **Continue with Google**, and finish consent.
3. You land back in the app signed in. In the browser dev tools, `localhost:8000` has a `pf_session` cookie and `GET http://localhost:8000/auth/me` returns 200.
4. Sign out, repeat with **Continue with GitHub**.
5. Start again and deny consent at the provider. See the known gap below for what happens today.

## Known gaps (backend)

- After a successful login Core's callback redirects to `FRONTEND_URL` + `/new`. With My sites (FE-34) the start page becomes `/sites`; Core should redirect to `/` so the frontend picks the start page.
- When the provider returns an error (for example denied consent: `?error=access_denied`) or the callback is invalid, Core answers `400` JSON instead of redirecting to `FRONTEND_URL` + `/login?error=<code>`. The login page already shows a safe message for `/login?error=...`; the redirect needs a Core change.
