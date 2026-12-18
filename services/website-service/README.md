# Website Service

The FastAPI process serves `GET /health` and runs the `profile.ready` consumer
and Website outbox relay. HTTP responses carry `X-Request-Id`. JSON logs include
the request or event correlation IDs, with the same field names as Core, and
every sent event is logged as `outbox.sent` with its ids. With
`WEBSITE_METRICS_PORT` set (9101 in `.env.example`) Prometheus metrics are served
on `http://localhost:9101/metrics`: HTTP responses, message processing time and
the Website outbox backlog. To trace one job across all services, and for the
alarm rules, see "Observability (BE-23)" in the Core Backend README.

## Local startup

From the repository root in PowerShell, with Docker running:

```powershell
py -3.12 -m venv .venv
$proofolioPython = '.\.venv\Scripts\python.exe'
& $proofolioPython -m pip install ./services/_shared/python './services/core-backend[dev]' './services/website-service[dev]'
& $proofolioPython scripts/dev.py up
Get-Content .env.example | ForEach-Object {
    if ($_ -match '^([A-Z][A-Z0-9_]*)=(.*)$') {
        Set-Item -Path ("Env:" + $Matches[1]) -Value $Matches[2]
    }
}
$env:CONTRACTS_DIR = (Resolve-Path .\contracts).Path
& $proofolioPython -m website_service
```

Use your local `.env` in the import command if you have customized the Compose
configuration. From a second terminal, check the HTTP shell:

```powershell
Invoke-WebRequest http://localhost:8001/health -Headers @{ 'X-Request-Id' = 'be16-local' } |
    Select-Object StatusCode, Content, Headers
docker build -f services/website-service/Dockerfile -t proofolio-website-service .
```

The Dockerfile uses the repository root as its build context and listens on
container port 8000. Set the database and SQS endpoints to addresses accessible
from the container.

| Environment variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL with Core and Website migrations applied |
| `INTERNAL_SERVICE_SECRET` | HMAC secret shared with Core Backend |
| `SQS_QUEUE_URL_WEBSITE_GENERATION` | Source queue for `profile.ready` |
| `SQS_DLQ_URL_WEBSITE_GENERATION` | Direct destination for profile, owner, or job mismatches |
| `SQS_QUEUE_URL_WEBSITE_PUBLISHING` | Destination for `website.publish.requested` outbox events |
| `SQS_QUEUE_URL_PROCESSING_RESULTS` | Destination for Website outbox events |
| `AWS_REGION`, `AWS_ENDPOINT_URL_SQS` | AWS region and optional local ElasticMQ endpoint |
| `CONTRACTS_DIR`, `TEMPLATE_REGISTRY_PATH` | Overrides for the bundled schemas and versioned manifest registry |
| `WEBSITE_SERVICE_PORT`, `LOG_LEVEL` | HTTP port (host default 8001) and JSON log level |

Use the local AWS credentials in `.env.example` for ElasticMQ and task-role
credentials on AWS. The queue permissions are receive, visibility changes and
delete on the source, plus send on results and the generation DLQ. The service
reads `core.profiles` and writes only the Website schema.

## Internal preview (BE-17)

`GET /internal/websites/{websiteId}/preview` is available on the private
Website Service origin configured as Core's `WEBSITE_SERVICE_URL`. Keep that
origin and the `/internal` path out of the public gateway.

Core sends `X-Service-Signature`, `X-Service-Timestamp`, `X-Actor-User-Id`,
and `X-Request-Id`. The BE-10 verifier checks the HTTP method, request path and
query, timestamp, actor and raw body. Timestamps outside the 60-second window
are rejected. After verification, the service checks the actor against the
website owner in PostgreSQL.

On success the service returns a flat `WebsitePreview`. It takes
`schemaVersion` and `content` from the persisted draft and uses the website
columns for identity, template version and status. Missing or invalid signing
credentials return `401 UNAUTHENTICATED`. Missing or foreign websites return
`404 NOT_FOUND`. An owned website with no draft returns `409 NOT_READY`.
Errors carry the standard body and request ID.

Use the [authenticated PowerShell check](../core-backend/README.md#verify-on-windows)
to exercise both services. From the local machine, a direct call with no
signature should return `401 UNAUTHENTICATED`.

```powershell
curl.exe -i 'http://localhost:8001/internal/websites/<websiteId>/preview'
```

## Website list (BE-25)

`GET /internal/websites` returns the signed actor's websites, newest first, as
`InternalWebsiteListResponse` (`websiteId`, `profileId`, `status`, `templateId`,
`slug` once reserved, `url` only while `PUBLISHED`, `createdAt`, `updatedAt`). The
user comes only from the signed `X-Actor-User-Id` header; the signature also covers
the query string, so a request cannot name another user. Core adds the `jobId` and
serves it as `GET /api/websites`.

## Publication requests (BE-20)

`POST /internal/websites/{websiteId}/publish` verifies the signed request body,
timestamp, and actor before reserving a slug for an owned website. Slugs must
be 1–63 ASCII lowercase letters, digits, or hyphens and must start and end
with a letter or digit. The service validates reserved names and returns
`422 VALIDATION_ERROR` with a `slug` detail.

An accepted request reserves the slug using `UNIQUE(slug)`, sets the website
and job to `PUBLISHING`, and writes `website.publish.requested` to the Website
outbox in one transaction. Core migration `core_0003` supplies the
compare-and-set routine for the [proposed BE-20 design](../../docs/Database%20Architecture/Database%20Architecture.md#42-website-service-ownership),
pending explicit approval from the Backend, Frontend, and AI teams. The
migration revokes `PUBLIC` execution. When the services use separate
PostgreSQL roles, the Website Service role needs an explicit `EXECUTE` grant
on `core.begin_website_publish(uuid, uuid, uuid)`. Its direct access to Core
tables is read-only.

For takeover, the slug holder must be an older website owned by the same
user. An active `PUBLISHING` reservation remains in place. A successful
transfer clears the old slug, sets the older website to `UNPUBLISHED`, and
reserves the slug for the newer website. Concurrent or foreign reservations
return `409 SLUG_TAKEN`. Idempotent repeats reuse the current publishing or
published result.

The outbox relay sends the event to `SQS_QUEUE_URL_WEBSITE_PUBLISHING`. A
failed publication can be retried after BE-21 records `PUBLISH_FAILED` and
BE-19 returns the job to `PREVIEW_READY`. The retry uses the stored draft and
reserved slug.

## Publisher (BE-21)

`website_service.publisher.PublishConsumer` consumes `website.publish.requested`
from `website-publishing` and turns the approved draft into the static site.

- **Checks:** the website must exist, belong to `userId`, and its profile must
  belong to `jobId`; otherwise the message stays on the queue and reaches
  `website-publishing-dlq` after 3 receives. A website already `PUBLISHED` under
  the same slug re-emits `website.published` without rendering or uploading
  again. A stale message (another slug, `PUBLISH_FAILED`, `UNPUBLISHED`) is
  acknowledged and logged.
- **Render:** the stored draft is re-validated against `website-draft` and sent
  with the stored `template_version` as a `RenderRequest`. Locally the publisher
  calls `POST {RENDER_WORKER_URL}/render`, signed with the BE-10 HMAC scheme. On
  AWS, set `RENDER_WORKER_LAMBDA_FUNCTION` and it invokes the Lambda (IAM).
  - Each call has a 10 s budget. A 5xx, a Lambda crash or a timeout is retried
    up to 3 times with backoff; any other answer (422, 404, …) is permanent.
  - Requests and responses over 6 MB are rejected.
  - The renderer version (`X-Renderer-Version`, or `rendererVersion` from
    Lambda) must be in `RENDERER_ALLOWED_VERSIONS`.
  - Every file must have the content type of its extension. JavaScript files
    and `<script` in HTML are rejected: published sites ship no client
    JavaScript.
- **Upload:** every file goes to
  `{S3_BUCKET_PUBLISHED_WEBSITES}/{slug}/{path}` with its content type,
  `index.html` last, so a half-finished upload is never served.
- **Outcome:** one transaction moves the website `PUBLISHING → PUBLISHED`
  (setting `s3_path` and `published_url = https://{slug}.{PUBLIC_SITE_DOMAIN}`)
  and writes `website.published` to the outbox. On failure, it moves the website
  to `PUBLISH_FAILED` and writes `website.failed` with
  `stage = WEBSITE_PUBLISHING`, `retryable = true` and `errorCode`:
  - `TIMEOUT` when the render calls timed out;
  - `RETRIES_EXHAUSTED` after repeated 5xx or crashes;
  - `PUBLISH_ASSET_ERROR` otherwise.
  The message is deleted after the commit. Database errors leave it for
  redelivery.
- **Retry:** a retry through the publish endpoint with the same slug renders
  again and overwrites the same keys, so it resumes safely.

The publisher starts only when a render worker, `S3_BUCKET_PUBLISHED_WEBSITES`,
`PUBLIC_SITE_DOMAIN` and `RENDERER_ALLOWED_VERSIONS` are configured; otherwise
the service logs `publisher.disabled`.

Tests: `tests/test_publisher.py`. The flow tests need `TEST_DATABASE_URL`. With
the render worker running (`RENDER_WORKER_URL=http://localhost:8010`), the golden
test checks that the uploaded `index.html` equals the render worker's golden
file, which its parity test ties to the preview.

For local hosting, set `PUBLIC_SITE_DOMAIN=localtest.me` and start the
[BE-22 hosting profile](../../infra/README.md#local-portfolio-hosting-be-22).
The Publisher's HTTPS link works with Caddy's local CA. The profile also supports
plain HTTP for direct local access.

## Generation and delivery

Intake validates the event, checks the profile's owner and job, and inserts
or locks the website by `profile_id`. An active lease defers the message for the
remaining seconds. An expired or unset lease on a `GENERATING` row can be
claimed. The worker renews the 15-minute lease and the message visibility every
minute while generating. The lease timestamp fences renewal and persistence.

The generator runs outside a database transaction. Successful and failed outcomes
commit together with their result events in `website.outbox`. The shared relay
publishes them to `processing-results` at least once. The request is acknowledged
after the commit. A duplicate for a completed draft or a recorded failure is
acknowledged. Ownership mismatches are copied to the DLQ before the original is
acknowledged. Invalid event payloads reach the DLQ via SQS redrive.

## Unpublish and delete

`POST /internal/websites/{websiteId}/unpublish` takes a `PUBLISHED` website
offline and returns it to `PREVIEW_READY`; `DELETE /internal/websites/{websiteId}`
removes the website and its published files. Both use the same signed headers as
preview (HTTP API Contracts §4.5, §4.6). On AWS the service role also needs
`s3:DeleteObject` and `s3:ListBucket` on the published bucket.

## Retry generation (BE-24)

Core calls the bodyless `POST /internal/websites/{websiteId}/retry-generation`
with the same timestamp, signed actor and HMAC headers as preview. The signed
actor must own the website. A missing or invalid signature returns
`401 UNAUTHENTICATED`, an unknown or foreign website returns `404 NOT_FOUND`,
and any state other than `GENERATION_FAILED` returns `409 JOB_NOT_RETRYABLE`.

A successful reset clears the error fields and reserves generation on the same
website row with a fresh five-minute lease. The response is an empty `200`.
The reservation has no worker owner. The original delivery uses the profile's
PostgreSQL creation time, and Core timestamps the retry on the same database
clock after the reset commits. While the reservation is unclaimed, intake
discards deliveries timestamped before it. The retry message claims the normal
15-minute worker lease immediately, including after the reservation deadline.
Workers hold one active lease at a time and can renew or persist work only while
their lease token still matches.

Run the [Core retry integration tests](../core-backend/README.md#retry-a-failed-job-be-24)
to exercise the signed private endpoint, reset-state checks, and claim without
waiting for the reservation to expire.

## Database

The database package owns `website.websites` and `website.outbox`.
`public.alembic_version_website` tracks its Alembic history. The foreign keys to
`core.users` and `core.profiles` require Core migrations to run first. Roll back
Website before Core.

Install both service packages, set `DATABASE_URL`, and apply or roll back the
migrations from the repository root using the
[local database guide](../../infra/README.md#database-migrations). The same guide
shows how to run the PostgreSQL migration tests in PowerShell.

Website generation can create a row before a draft or a template version exists.
Once available, the stored draft consists of `schemaVersion` and `content` from
`WebsiteDraft`. The row holds the identifiers, template information, and status.
`slug` stays nullable through the draft lifecycle and becomes NULL again when a
new website takes over the slug.

## Website Generator (AI-16)

The Website Service intake calls the installed Python package with a validated
`UnifiedProfile` and `TemplateManifest`.

```python
from website_generator import generate_draft

draft = generate_draft(profile, manifest)
```

Set `CONTRACTS_DIR` to the repository's `contracts/` folder when running from an
installed package. The generator uses the shared `LLM_*` environment and
`ANTHROPIC_API_KEY` with the generation model role. Pass `llm=` to reuse a client
or to supply a fake in tests.

The generator takes section order, supported sections, and `maxItems` from the
manifest. It supplies the section structure and factual fields to the model as
untrusted JSON. The shared LLM client validates the response and handles retries.
If the model still fails, the generator returns a validated draft built directly
from the profile. A profile that cannot fill the required template sections
raises `AI_OUTPUT_INVALID`.

Run `python scripts/dev.py backend-test` from the repository root to verify the
generator with the Classic and Minimal manifest fixtures. Local startup can use
`LLM_PROVIDER=fake` as configured in `.env.example`. The intake tests inject a
deterministic schema-valid generator and manually construct `profile.ready`
events so they can run independently of BE-15 and the LLM provider.

## Verification

Start the local PostgreSQL container with
`docker compose --env-file .env.example -f infra/compose/docker-compose.yml up -d --wait postgres`,
or use another PostgreSQL server. The URL must point to a maintenance database
with `CREATEDB` access. The tests create and clean up their own databases.

```powershell
$proofolioPython = '.\.venv\Scripts\python.exe'
$env:TEST_DATABASE_URL = 'postgresql://proofolio:proofolio@localhost:5432/postgres'
& $proofolioPython scripts/dev.py backend-test
& $proofolioPython scripts/dev.py migration-test
```

For a queue check, use a local test profile with no website yet. Set the three
shell variables below to the UUIDs on its persisted profile row and run this
in a terminal with the local settings loaded.

```powershell
@{
    schemaVersion = 1
    eventId = [guid]::NewGuid().ToString()
    event = 'profile.ready'
    occurredAt = [datetime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ')
    jobId = $testJobId
    userId = $testUserId
    profileId = $testProfileId
    templateId = 'minimal'
} | ConvertTo-Json -Compress | & $proofolioPython -c "import boto3, os, sys; sqs = boto3.client('sqs', endpoint_url=os.environ['AWS_ENDPOINT_URL_SQS'], region_name=os.environ['AWS_REGION']); print(sqs.send_message(QueueUrl=os.environ['SQS_QUEUE_URL_WEBSITE_GENERATION'], MessageBody=sys.stdin.read())['MessageId'])"
```

Check for a `PREVIEW_READY` row in `website.websites` and a matching sent
`website.generated` row in `website.outbox`. The same event is delivered to
`processing-results`.
