# Core Backend

The FastAPI service listens on port 8000. `GET /health` returns `{"status":"ok"}`
and checks that the HTTP process is running. All responses include `X-Request-Id`.

## Authentication (BE-10)

OAuth routes live at `/auth/*`, outside `/api`. The frontend starts login with a top-level
navigation to `/auth/google/start` or `/auth/github/start`; each provider redirects to its
`/auth/{provider}/callback`. Register those callback URLs against `OAUTH_REDIRECT_BASE_URL`.
`/auth/me` returns the signed-in user and CSRF token; `/auth/logout` revokes the session.
`/auth/test-login` is available only with `APP_ENV=local` and localhost frontend/callback
origins. It is intended for local end-to-end tests, never deployment.

The provider code exchange happens in Core. Both providers use PKCE S256 and a signed,
short-lived, host-only OAuth state cookie. Only identity scopes are requested. Provider tokens
are used once to read identity, then discarded. The provider's stable user ID identifies an
account; matching email addresses across providers are not merged.

`pf_session` is a Secure, HttpOnly, SameSite=Lax, host-only cookie with `Path=/`. The database
stores its SHA-256 hash and a separate CSRF token. Sessions expire after seven days of inactivity;
`/auth/me` and routes using `require_user` extend both the database expiry and cookie lifetime.
Browser POST, PUT, PATCH and DELETE requests under `/api/` and `/auth/logout` require
`X-CSRF-Token` from `/auth/me`. Missing or wrong tokens return `403 CSRF_INVALID`.
Cross-origin frontend requests must use credentials; CORS allows the configured `FRONTEND_URL`
and the `X-CSRF-Token` header. The reverse proxy must preserve the `/auth` and `/api` paths
and route both to Core. `avatarUrl` is currently null because the established `core.users`
schema has no avatar column.

Internal HTTP signatures use `proofolio_http_auth` from `proofolio-shared` and the existing vectors in
`contracts/hmac/test-vectors.json`. The timestamp, actor ID, path with query and raw body bytes
are covered by the signature.

## Run locally

With Python 3.12 active in a virtual environment, install from the repository root.

```sh
python -m pip install ./services/_shared/python './services/core-backend[dev]' ./services/website-service
```
Use non-editable installations for backend validation to match CI.
Editable installations may cause mypy import-resolution errors for the
shared Python packages. Reinstall the local packages after modifying them.

Export the settings from the root `.env.example` or supply them through your
environment. The service reads environment variables directly. For example, the
following POSIX shell commands run it with local settings.

```sh
set -a
. ./.env.example
set +a
python -m core_backend
```

Set `FRONTEND_URL` to the exact browser origin. Leave `AWS_ENDPOINT_URL_S3` and
`AWS_ENDPOINT_URL_SQS` unset on AWS to use the default AWS endpoints. Set the
bucket names, queue URLs, `DATABASE_URL`, `SESSION_SECRET`, and
`INTERNAL_SERVICE_SECRET` for the target environment. The example secrets are
for local use only.

## Container

Build from the repository root so Docker can include the shared Python contracts.

```sh
docker build -f services/core-backend/Dockerfile -t proofolio-core-backend .
docker run --rm --env-file .env.example -p 8000:8000 proofolio-core-backend
```

## Database and checks

Core owns the `core` schema and tracks its migration history in
`public.alembic_version_core`. For commands to start PostgreSQL, configure
`DATABASE_URL`, apply migrations, and roll back both services, see the
[local database guide](../../infra/README.md#database-migrations).

Run from the repository root after installing the development dependencies.

```sh
python scripts/dev.py backend-test
```

With PostgreSQL running, `python scripts/dev.py migration-test` uses the
maintenance connection in `TEST_DATABASE_URL` to test a full migration cycle and
database constraints on disposable databases. The `/health` endpoint continues
to report HTTP process health.
