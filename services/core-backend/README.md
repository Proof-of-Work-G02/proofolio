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

## Job ingestion (BE-11)

`POST /api/jobs` accepts multipart `cv` and `templateId`, with optional
`githubUsername` and `linkedinPdf`. Existing session and CSRF checks run before
the body is parsed. `UPLOAD_MAX_BYTES` defaults to 10485760 bytes (10 MiB) **per
file**, including streamed requests without Content-Length. Text parts are limited
to 4 KiB; the request allows two files, two text parts and 64 KiB of multipart
overhead beyond the combined file limit. Temporary parser files are closed after
each request. No S3 PUT occurs until all fields and both files pass validation.

CV format detection checks PDF structure and page trees, or DOCX ZIP integrity,
required XML parts and package relationships; LinkedIn accepts valid PDF structure
only. The filename extension must agree with the detected format. Client MIME
headers are not trusted. Semantic extraction, encrypted PDFs and whether a PDF is
a LinkedIn export remain the extraction workers' responsibility.

GitHub HTTPS profile URLs normalize to usernames using the shared contract's
username pattern. Unknown template ids return `400 BAD_REQUEST`, per Template
System Spec §7 and OpenAPI; `is_known_template` checks them against the bundled
registry.
Invalid field values return `422 VALIDATION_ERROR` with safe field details.

Private objects use `S3_BUCKET_UPLOADS` (`portfolio-uploads`), with keys
`{userId}/{jobId}/cv.pdf` or `cv.docx`, and `linkedin-profile.pdf`. Ingestion
generates the UUID job id. The S3 adapter uses the existing endpoint and S3
credentials locally, or the AWS credential chain in deployment. Bucket policy
must remain private (KAN-8); PUT never supplies a public ACL. Storage calls make
at most three attempts with the Failure Handling Design §4.1 backoff. A failed
upload attempts to remove all keys attempted by this request, then returns 503.
Cleanup is best effort during an S3 outage; failure is logged without document data.

Job creation writes the job, submitted source tasks, and validated request events
to the Core outbox in one transaction. A background relay sends pending events to
their configured SQS queues and advances the job to `PROCESSING` once all request
events are sent. SQS may receive a duplicate if the relay stops after publishing;
consumers use the task ID for idempotency.

### Ingestion checks

Unit/HTTP tests are part of `python scripts/dev.py backend-test`. With the local
stack running (`python scripts/dev.py up --skip-migrations`), run from repo root:

```sh
python -m pytest services/core-backend/tests/test_ingestion.py -m integration
```

This explicitly selected suite runs the same endpoint cases against RustFS and
checks unsigned GET returns 403. Each test creates and removes its own private
bucket; it never clears `portfolio-uploads`. PostgreSQL is replaced by the
existing auth test database and BE-12 by the test creator. This is S3 integration,
not an end-to-end job orchestration test. The tests use `.env.example` settings.
On Windows set `$env:PYTHONUTF8='1'` before `backend-test` so the existing
Website Service fixture tests read Romanian text as UTF-8.

## Job status and templates (BE-13)

`GET /api/jobs/{jobId}` returns the signed-in user's job. Unknown, malformed and
other users' ids all return `404`. `websiteId` appears once the website exists,
`slug` and `url` once the job is `PUBLISHED`, and `error` only when it is `FAILED`.
The code that handles result events must set `failed_stage`, `error_code`,
`error_message` and `failed_retryable` together, and `slug` and `published_url`
when it handles `website.published`.

`GET /api/templates` (signed in) is served from `registry.json`, read once at
startup and kept in memory. The path is `TEMPLATE_REGISTRY_PATH`, or
`packages/templates/registry.json` in a checkout. `STATIC_ASSET_BASE_URL` (https,
required) is the base of `thumbnailUrl`, which includes the template version. The
registry is an array of complete manifests, including every released version; the
endpoint returns only the latest version per template id. The image build fails on
an invalid registry and records all bundled versions in `/app/template-versions.txt`.

## Website preview (BE-17)

`GET /api/websites/{websiteId}/preview` requires a `pf_session` cookie. Core
looks up the website's profile and job in PostgreSQL and checks ownership before
sending the internal request. This lookup works as soon as the website row exists.
Only the Website Service reads the draft. If the services use separate PostgreSQL
roles, Core needs `USAGE` on the `website` schema and read access to
`website.websites` columns `id`, `profile_id`, and `user_id` for the ownership lookup.

Set `WEBSITE_SERVICE_URL` to the private Website Service origin
(`http://localhost:8001` for two host processes, or the private service DNS
name and port for containers). Configure the same `INTERNAL_SERVICE_SECRET` on
both services. Core signs the GET using the session user's ID and forwards the
request ID for tracing. The browser's cookie stays in Core. The public gateway
routes `/auth` and `/api` to Core and keeps `/internal` private.

The `200` response is a flat `WebsitePreview` with `schemaVersion`,
`websiteId`, `profileId`, `templateId`, `templateVersion`, `status`, and
`content`. Both services validate it against the shared JSON Schema. Core
returns `401 UNAUTHENTICATED` for a missing session, `404 NOT_FOUND` for a
missing or foreign website, and `409 NOT_READY` when the owner has no draft yet.
A failed call or invalid success response from the Website Service returns
`503 SERVICE_UNAVAILABLE`. Successful previews carry `Cache-Control: no-store`.

### Verify on Windows

Apply both database migrations and start Core and the Website Service with the
settings from `.env.example`. See [Website Service startup](../website-service/README.md#local-startup).
For the local login below, use a job that has already generated a draft for the
local test user. For an OAuth-owned draft, sign in as that owner and use the
corresponding session.

```powershell
$core = 'http://localhost:8000'
$jobId = '<job id owned by the local test user>'
$cookieJar = [IO.Path]::GetTempFileName()
try {
    curl.exe --fail-with-body --silent --show-error --cookie-jar $cookieJar -X POST "$core/auth/test-login"
    if ($LASTEXITCODE -ne 0) { throw 'Local test login failed' }
    $job = curl.exe --fail-with-body --silent --show-error --cookie $cookieJar "$core/api/jobs/$jobId" |
        ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or -not $job.websiteId) { throw 'The job has no website ID yet' }
    curl.exe -i --cookie $cookieJar "$core/api/websites/$($job.websiteId)/preview"
    curl.exe -i "$core/api/websites/$($job.websiteId)/preview"
    curl.exe -i "$core/internal/websites/$($job.websiteId)/preview"
} finally {
    Remove-Item -LiteralPath $cookieJar
}
```

The preview calls return `200` with the cookie and `401` without it. The
internal path on Core returns `404`. The PostgreSQL migration suite includes a
preview integration test that creates its own session and draft in a disposable
database.

## Website publishing (BE-20)

`POST /api/websites/{websiteId}/publish` accepts `{"slug":"example"}` and
requires a session cookie and `X-CSRF-Token` from `GET /auth/me`. Core verifies
website ownership with the same lookup as preview and signs the POST body
with the Website Service secret. A successful response is `202 PUBLISHING`.
A repeat for the same website and slug returns `202` while publishing or
`200 PUBLISHED` with the URL after publishing. Poll `GET /api/jobs/{jobId}`
for the result.

Missing or foreign websites return `404 NOT_FOUND`. Invalid or reserved slugs
return `422 VALIDATION_ERROR` with a `slug` detail. A held slug returns
`409 SLUG_TAKEN`, and a published website rename returns `409 SLUG_CONFLICT`.
If the website or job cannot start publishing yet, the response is
`409 NOT_READY`.

`POST /api/websites/{websiteId}/unpublish` and `DELETE /api/websites/{websiteId}`
use the same session, CSRF and ownership checks and forward a signed request
(HTTP API Contracts §3.7, §3.8). Apply migration `core_0004` first.

### Verify publishing on Windows

Apply the migrations, start both services, and choose a website in
`PREVIEW_READY` owned by the local test user. Use a disposable local stack
and an available slug. [Website Service startup](../website-service/README.md#local-startup)

```powershell
$core = 'http://localhost:8000'
$websiteId = '<ready website UUID>'
$jobId = '<associated job UUID>'
$jar = [IO.Path]::GetTempFileName()
$body = '{"slug":"be20-example"}'
try {
    curl.exe -fsS -c $jar -X POST "$core/auth/test-login"
    if ($LASTEXITCODE -ne 0) { throw 'Local test login failed' }
    $me = curl.exe -fsS -b $jar "$core/auth/me" | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0 -or -not $me.csrfToken) { throw 'Could not load the session' }
    $body | curl.exe -i -b $jar -H "X-CSRF-Token: $($me.csrfToken)" --json '@-' "$core/api/websites/$websiteId/publish"
    curl.exe -fsS -b $jar "$core/api/jobs/$jobId"
} finally {
    Remove-Item -LiteralPath $jar
}
```

The PostgreSQL integration suite uses a fake publisher to verify asynchronous
job status, failure recovery, and retry. The Website Publisher (BE-21) produces
publication results in deployment, and BE-19 handles `website.failed` in Core.

## My sites (BE-25)

`GET /api/websites` (session required) returns the caller's websites, newest
first, as `WebsiteListResponse`:
`{ websites: [{ websiteId, jobId, status, templateId, slug?, url?, createdAt, updatedAt }] }`.

Core asks the Website Service with the signed internal call
`GET /internal/websites` (the user is the signed `X-Actor-User-Id` header), then
adds each website's `jobId` from the profile it was generated from. A website whose
profile does not belong to the caller in Core is dropped, never shown. `slug`
appears once reserved and `url` only while the site is `PUBLISHED`. A user with no
websites gets `{ "websites": [] }`. If the Website Service is unreachable or answers
something outside the contract, the response is `503 SERVICE_UNAVAILABLE`.

```powershell
curl.exe -s http://localhost:8000/api/websites -H "Cookie: pf_session=<session>"
```

## Processing results (BE-14)

A daemon thread long-polls `processing-results` and handles `processing.completed`
and `processing.failed` (`core_backend.results`). Each result locks its job row, so
results for one job apply one at a time, and every status change is a
compare-and-set. A duplicate, a mismatched `attempt`, or a result for a task
that is no longer `PENDING` is acknowledged without changes. An omitted `attempt`
means 1.

- `processing.completed`: the file at `resultS3Key` in `S3_BUCKET_EXTRACTION_RESULTS`
  is read and validated against its result schema, and its `jobId` and `taskId` must
  match the event. A valid file marks the task `COMPLETED` and adds an
  `extraction_results` row with the key and a JSONB copy. An invalid file marks the
  task `FAILED` with `AI_OUTPUT_INVALID`.
- `processing.failed`: the task becomes `FAILED` with the event's `errorCode` and
  `errorMessage`. The event's `attempts` is logged, because `job_tasks` has no column
  for it.
- A failed CV fails the job: `failed_stage`, `error_code`, `error_message`,
  `failed_retryable`, `failed_at` and `status_changed_at` are set together. A failed
  GitHub or LinkedIn task appends a `JobWarning` to `jobs.warnings`.
- Once every task is terminal and the CV is `COMPLETED`, the job moves from `QUEUED`
  or `PROCESSING` to `AGGREGATING`. Only the caller that made this change runs
  aggregation (below), after commit. Tests can replace it through
  `app.state.aggregate`.
- Unknown job or task ids, a task from another job, a wrong `sourceType`, a
  `processing.failed` whose `userId` does not own the job, and messages that fail
  their schema are not deleted, so they reach `processing-results-dlq` after
  `maxReceiveCount`. Database and S3 errors also leave the message for redelivery.

## Retry a failed job (BE-24)

Send a bodyless `POST /api/jobs/{jobId}/retry` with the owner's session cookie
and `X-CSRF-Token`. A supported retryable failure returns `202` with the same
job status schema as GET. An ineligible job returns `409 JOB_NOT_RETRYABLE`.
Publishing retries use the publish endpoint.

- Extraction retry locks the job, resets only failed tasks, and commits the
  incremented attempts and new request events together. Core reads the original
  input references from retained extraction request rows in its outbox. Keep these
  rows and the uploaded source objects for as long as a job can be retried.
- Optional-source results can finish while the job displays a retryable CV
  failure. Core keeps the original job failure and does not advance it. The CV
  retry reuses completed results. Workers isolate retry objects under
  `<jobId>/<taskId>/attempt-<n>/<source>.json` starting at attempt 2. First
  attempts use the original keys.
- Generation retry verifies the website matches the job's existing profile and
  owner, then commits `FAILED → GENERATING` with a durable outbox intent.
  The relay resets the same website through the signed internal API, then commits
  the outbox row as ready to publish `profile.ready` with the original profile
  and template. A lost reset response leaves the intent available. A failed
  queue send retries delivery from the prepared row.
- BE-19 supplies the persisted generation failure on the Core job. The BE-24
  PostgreSQL integration test seeds that state and verifies recovery through
  an actual signed call to the Website Service and the existing result consumer.

Deploy the updated Website Service and all three extraction worker pools before
enabling retry in Core. Drain the older workers first. They echo later attempt
numbers but can still reuse a first-attempt S3 object. The worker and shared
Python changes are owned by the AI team. The checked-in result schema
descriptions show first-attempt keys. The completion event accepts relative keys
for every attempt. Updating those schema descriptions belongs in a separate
contracts PR approved by all three teams.

Use these PowerShell commands with the Core service running locally and
`$jobId` set to an owned retryable failed job.

```powershell
$core = 'http://localhost:8000'
$jar = [System.IO.Path]::GetTempFileName()
try {
    curl.exe -fsS -c $jar -X POST "$core/auth/test-login"
    $csrf = (curl.exe -fsS -b $jar "$core/auth/me" | ConvertFrom-Json).csrfToken
    curl.exe -sS -i -b $jar -H "X-CSRF-Token: $csrf" -X POST "$core/api/jobs/$jobId/retry"
    curl.exe -fsS -b $jar "$core/api/jobs/$jobId"
} finally {
    Remove-Item -LiteralPath $jar
}
```

Set `TEST_DATABASE_URL` to the disposable PostgreSQL maintenance database.
Run the focused integration tests from the repository root.

```powershell
Push-Location services/core-backend
try {
    & ../../.venv/Scripts/python.exe -m pytest -q migration_tests/test_retry_db.py
} finally {
    Pop-Location
}
```

## Website events (BE-18)

The same consumer handles the Website Service results (SQS Event Contracts §6.2,
§6.4). Each event locks the job row and changes it only by compare-and-set.

- `website.generated`: `GENERATING → PREVIEW_READY`, setting `website_id`. The
  `profileId` must be the job's profile.
- `website.published`: `PUBLISHING → PUBLISHED`, copying `slug` and `url` into
  `slug` and `published_url` exactly as sent. `GET /api/jobs/{jobId}` returns them
  once the job is `PUBLISHED`. The `websiteId` must be the job's website.
- A job in any other status, a duplicate or a late event is acknowledged without
  change and logged. The one exception (Failure Handling Design §7.4) is
  `website.published` for a `FAILED` job: the slug and URL are recorded, and the job
  stays `FAILED`.
- An unknown job, a job owned by another `userId`, or a profile or website that
  does not belong to the job is not deleted, so it reaches the DLQ.
- `website.failed` is described under Failure handling.

## Failure handling

The goal is that no job stays in a working status forever. The consumer, the DLQ
listener and the watchdog share the "mark failed" operations in
`core_backend.failures`, all compare-and-set. Messages that Core writes itself come
from one table in `core_backend.failure_messages`.

- `website.failed` with `WEBSITE_GENERATION`: `GENERATING → FAILED`, keeping the
  `websiteId` so a retry reuses the website. With `WEBSITE_PUBLISHING`:
  `PUBLISHING → PREVIEW_READY` with the error columns set, so the draft is kept.
  `GET /api/jobs/{jobId}` returns that `error` until a publish succeeds. The stored
  message is from Core's table, not the event's `errorMessage`. An `errorCode`
  outside the contract fails validation and reaches the DLQ.
- **DLQ listener** (`core_backend.dlq`) reads all six DLQs every
  `DLQ_POLL_INTERVAL_SECONDS` (60). It takes only identifiers from a message,
  checks them against the database and marks the task or job failed with
  `RETRIES_EXHAUSTED`. Missing or inconsistent ids only log an alarm
  (`dlq.poison`). Messages are never deleted or sent again; `dlq_seen` stops a
  second handling. Every dead letter is logged at `ERROR`.
- **Watchdog** (`core_backend.watchdog`) runs every `WATCHDOG_INTERVAL_SECONDS` (30)
  and compares `jobs.status_changed_at` with
  `WATCHDOG_{STATUS}_TIMEOUT_SECONDS`:

  | Status | Default | When it is exceeded |
  | --- | --- | --- |
  | `QUEUED`, `PROCESSING` | 5 min, 30 min | Pending tasks fail with `TIMEOUT`; the CV fails the job, an optional source adds a warning |
  | `AGGREGATING` | 5 min | Aggregation runs once more; if it does not finish, the job fails |
  | `GENERATING` | 30 min | The job fails |
  | `PUBLISHING` | 10 min | Back to `PREVIEW_READY` |

  A job that times out in `AGGREGATING` is stored with stage `WEBSITE_GENERATION`,
  because the contracts have no aggregation stage.

Core does not write `website.websites`. After a `GENERATING` or `PUBLISHING`
timeout or dead letter, the website row keeps its status until the Website Service
changes it.

## Profile aggregation (BE-15)

`core_backend.aggregation.ProfileAggregator` builds the unified profile
(Shared Data Contracts §8) for a job in `AGGREGATING`.

- It reads the result of every `COMPLETED` task from S3 and validates it again.
  Failed optional sources have no result; their warnings stay in `jobs.warnings`
  and are not copied into the profile.
- `build_unified_profile` merges the results:
  - Scalar fields come from the CV, then LinkedIn. GitHub has no profile-level
    fields.
  - List entries are appended in source order (CV, LinkedIn, GitHub) and never
    reordered. An entry that matches an existing one is merged into it: missing
    fields are filled, existing values are never replaced. Work experience
    matches on normalized company and position with overlapping dates; unknown
    dates never rule a match out.
  - Skills and links are de-duplicated ignoring case and punctuation.
  - Each GitHub repository becomes a project listing all its technologies.
    Only `OBSERVED` technologies are added to skills; `INFERRED` ones are not.
  - Every value has a provenance entry: a JSON Pointer into the stored document
    and a pointer into the source result (for a technology, the source entry
    that carries its `certainty`).
- The document is validated against `unified-profile.schema.json` and does not
  repeat `jobId`, `userId` or `profileId`.
- One transaction locks the job, inserts the profile with
  `ON CONFLICT (job_id) DO NOTHING`, writes the `profile.ready` outbox row
  (queue `website-generation`, with `templateId` from `jobs.template_id`) and
  moves the job `AGGREGATING → GENERATING`. A repeat run finds the profile, or
  inserts no row, and publishes nothing.
- An unreadable or invalid result stops aggregation; the job stays `AGGREGATING`
  until the watchdog fails it with `TIMEOUT`.
- Golden outputs live in `tests/golden/aggregation/`. After an intended change to
  the merge rules, regenerate them with `UPDATE_GOLDEN=1 pytest
  tests/test_aggregation.py` and review the diff.

## Observability (BE-23)

### Correlation ids in logs

Every service writes one JSON object per line with the same field names
(Communication Standards §10 and §13): `timestamp`, `level`, `service`,
`message`, `event`, and the ids `requestId`, `jobId`, `taskId`, `eventId`,
`profileId`, `websiteId`, plus `stage`, `errorCode`, `attempt`, `receiveCount`,
`status` and `outcome` where they apply. No personal data and no document
contents are logged.

How the ids get from one service to the next:

| Boundary | How the ids travel |
|---|---|
| Browser → Core | `X-Request-Id` (Core creates one when it is missing and returns it). The response line also carries `jobId` and `websiteId` from the route. |
| Core → Website Service (HTTP) | `X-Request-Id` is forwarded. |
| Any service → SQS → any service | The event body carries `jobId`, `eventId`, and `taskId`, `profileId` or `websiteId` as its contract defines. Each consumer puts them on every line it writes while it handles the message, and every relay logs `outbox.sent` with the ids of the event it sent. |

`requestId` is not copied into events: the event schemas in `contracts/` do not
allow extra fields. `jobId` links the HTTP lines to the queue lines.

### Trace one job locally

1. Run Core and the Website Service with their output saved to files (PowerShell,
   from the repository root, settings loaded as in "Run locally"):

   ```powershell
   New-Item -ItemType Directory -Force logs | Out-Null
   python -m core_backend 2>&1 | Tee-Object logs/core.log
   python -m website_service 2>&1 | Tee-Object logs/website.log   # second terminal
   ```

2. Run a job, take its `jobId` from the `POST /api/jobs` response, and collect
   the AI workers' lines too:

   ```powershell
   docker compose -f infra/compose/docker-compose.yml logs --no-log-prefix cv-extraction github-analysis linkedin-extraction > logs/workers.log
   ```

3. Show the job's whole journey, in time order:

   ```powershell
   $job = '<jobId>'
   Get-Content logs/*.log | Where-Object { $_ -like "{*`"jobId`": `"$job`"*" } |
     ForEach-Object { $_ | ConvertFrom-Json } | Sort-Object timestamp |
     Format-Table timestamp, service, event, eventType, taskId, websiteId, status, errorCode, message
   ```

   With `jq`: `cat logs/*.log | jq -c "select(.jobId == \"$job\")" | sort`.

A finished job shows, in order: `job.created` (one line per task),
`outbox.sent` for each extraction request, the workers' lines for each `taskId`,
`result.handled` for each `processing.completed`, `profile.aggregation`,
`outbox.sent` for `profile.ready`, the Website Service's generation and its
`outbox.sent` for `website.generated`, and the publish request and
`website.published` lines when the site is published. A line with an HTTP
`requestId` but no `jobId` (for example a rejected upload) is found by its
`requestId`, which the response header returns.

### Metrics

With `CORE_METRICS_PORT` set (9100 in `.env.example`) Core serves Prometheus
metrics on `http://localhost:9100/metrics`; the Website Service does the same on
`WEBSITE_METRICS_PORT` (9101). The port is separate from the API, so the public
load balancer never exposes it. Leave the variable empty to turn it off.

| Metric | What it counts |
|---|---|
| `proofolio_http_requests_total{service,method,route,status}` | HTTP responses by route template and status |
| `proofolio_jobs{status}` | Jobs by current status; `PREVIEW_READY`, `PUBLISHED` and `FAILED` are the final ones |
| `proofolio_failed_jobs{failed_stage,error_code}` | `FAILED` jobs, for the failed-jobs dashboard |
| `proofolio_consumer_processing_seconds{service,consumer,outcome}` | Time to handle one message (`processing-results`, `website-generation`, `website-publishing`) |
| `proofolio_outbox_backlog{service}`, `proofolio_outbox_oldest_age_seconds{service}` | Unsent outbox rows of Core and of the Website Service |
| `proofolio_sqs_messages{queue,state}` | Depth of the six queues and six DLQs (`visible`, `in_flight`, `delayed`) |
| `proofolio_watchdog_timeouts_total{status}` | Jobs the watchdog timed out |
| `proofolio_dlq_messages_total{queue,outcome}` | Dead letters the DLQ listener handled |
| `proofolio_metrics_source_up{service,source}` | 0 when PostgreSQL or SQS could not be read for a scrape |

Job counts, the outbox and queue depth are read when the endpoint is scraped, so
they are right after a restart; the others count from process start.

### Alarms

The alarm rules are in [`infra/monitoring/alerts.yml`](../../infra/monitoring/alerts.yml):
any message in a DLQ, unconsumed `processing-results`, outbox backlog, watchdog
timeouts above a threshold, and a metrics source or service being down. To see them
evaluated locally:

```powershell
docker compose -f infra/compose/docker-compose.yml --profile monitoring up -d prometheus
```

then open `http://localhost:9090/alerts`. The CloudWatch alarms for AWS (DLQs and
`processing-results` age, on the native SQS metrics) are a Terraform stub in
[`infra/terraform/monitoring/alarms.tf`](../../infra/terraform/monitoring/alarms.tf)
for KAN-10.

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
