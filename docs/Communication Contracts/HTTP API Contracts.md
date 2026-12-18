# HTTP API Contracts

**Project:** AI-Powered Personal Website Generator  
**Scope:** MVP / Happy Flow  
**Communication Protocol:** HTTP/HTTPS REST

## 1. Purpose

This document defines the HTTP communication contracts between the application's components.

It specifies the available endpoints, request and response structures, authentication requirements, validation rules, HTTP status codes, and service responsibilities.

The objective is to establish consistent interfaces that allow the Frontend, Core Backend Service, and Website Service to be developed and tested independently.

Detailed asynchronous communication is documented separately in **SQS Event Contracts**, while reusable JSON structures are defined in **Shared Data Contracts**.

## 2. HTTP Communication Architecture

The application uses two HTTP communication boundaries.

### 2.1 Frontend → Core Backend Service

The Core Backend Service is the single entry point for frontend application requests.

Responsibilities:

- Authenticate and authorize incoming requests.
- Receive and validate submitted user data.
- Create processing jobs.
- Provide job status information.
- Retrieve website previews.
- Forward authorized publishing requests.

The Frontend must not communicate directly with internal processing services or the Website Service.

### 2.2 Core Backend Service → Website Service

The Core Backend Service communicates with the Website Service through internal REST endpoints.

This communication is used for:

- Retrieving generated website drafts.
- Publishing approved websites under unique subdomains.

Internal endpoints must not be publicly accessible.

### 2.3 AI Processing Services

The CV Extraction, GitHub Analysis, and LinkedIn Extraction services do not expose HTTP endpoints as part of the MVP Happy Flow.

They communicate asynchronously through Amazon SQS and exchange large processing results through private Amazon S3 storage.

## 3. Public API — Frontend ↔ Core Backend

**Base path:** `/api`

Authentication endpoints are the exception: `GET /auth/google/start`,
`GET /auth/google/callback`, `GET /auth/github/start`,
`GET /auth/github/callback`, `GET /auth/me` and `POST /auth/logout` live at
the root `/auth` path. The local-only `POST /auth/test-login` follows the same
path. FE-21 and FE-23 should navigate to `/auth/{provider}/start` on the Core
origin and call `/auth/me` with credentials after the callback redirects to the
frontend. The reverse proxy routes both `/auth/*` and `/api/*` to Core without
rewriting either path. The `pf_session` cookie has `Path=/`, is host-only, and
cross-origin frontend calls must send credentials; Core's CORS allowlist uses
`FRONTEND_URL` and permits `X-CSRF-Token`.

| Method | Endpoint | Description |
| --- | --- | --- |
| POST | `/api/jobs` | Submit portfolio sources and create a processing job |
| GET | `/api/jobs/{jobId}` | Retrieve processing job status |
| GET | `/api/websites/{websiteId}/preview` | Retrieve generated website preview |
| POST | `/api/websites/{websiteId}/publish` | Publish an approved website (asynchronous) |
| POST | `/api/jobs/{jobId}/retry` | Retry a failed job |
| GET | `/api/websites` | List the signed-in user's websites ("My sites") |
| POST | `/api/websites/{websiteId}/unpublish` | Take a published website offline and back to draft |
| DELETE | `/api/websites/{websiteId}` | Delete a website |

All of these endpoints require an authenticated user.

### 3.1 POST /api/jobs

**Purpose**

Creates a new portfolio generation job based on the user's submitted data sources and selected website template.

**Content-Type:** `multipart/form-data`

**Request Parameters**

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| cv | File | Yes | User's CV document |
| githubUsername | String | No | GitHub username |
| linkedinPdf | File | No | User-exported LinkedIn profile PDF |
| templateId | String | Yes | Selected website template identifier |

**Processing Behavior**

1. Validate the authenticated user and submitted parameters.
2. Validate the uploaded documents.
3. Store uploaded files in private Amazon S3 storage.
4. Create a processing job in PostgreSQL.
5. Create individual tasks for the submitted sources.
6. Dispatch processing requests to the corresponding SQS queues.
7. Return the processing job identifier.

Only the services corresponding to submitted sources are invoked.

**Success Response — 202 Accepted**

```json
{
  "jobId": "job-456",
  "status": "QUEUED",
  "tasks": [
    {
      "taskId": "task-789",
      "sourceType": "CV",
      "status": "PENDING"
    },
    {
      "taskId": "task-790",
      "sourceType": "GITHUB",
      "status": "PENDING"
    }
  ]
}
```

The response confirms that the processing job was accepted, not that extraction or website generation has finished.

### 3.2 GET /api/jobs/{jobId}

**Purpose**

Retrieves the current processing status of a portfolio generation job.

**Path Parameters**

| Parameter | Type | Description |
| --- | --- | --- |
| jobId | String | Unique processing job identifier |

**Processing Behavior**

1. Authenticate the requesting user.
2. Verify ownership of the requested job.
3. Retrieve job and task information from PostgreSQL.
4. Return the current processing status.

**Success Response — 200 OK**

```json
{
  "jobId": "job-456",
  "status": "PREVIEW_READY",
  "tasks": [
    {
      "taskId": "task-789",
      "sourceType": "CV",
      "status": "COMPLETED"
    },
    {
      "taskId": "task-790",
      "sourceType": "GITHUB",
      "status": "COMPLETED"
    }
  ],
  "websiteId": "website-456",
  "warnings": [
    {
      "sourceType": "LINKEDIN",
      "errorCode": "SOURCE_UNREADABLE",
      "message": "The LinkedIn PDF could not be read. Your site was built from your CV."
    }
  ]
}
```

**Job Statuses**

| Status | Description |
| --- | --- |
| QUEUED | Job created and waiting for processing |
| PROCESSING | Source extraction or analysis in progress |
| AGGREGATING | Extracted information is being combined |
| GENERATING | Website draft is being generated |
| PREVIEW\_READY | Generated website is ready for preview |
| PUBLISHING | Publication has been requested and is in progress |
| PUBLISHED | Website successfully published |
| FAILED | Job could not complete successfully |

The `websiteId` becomes available after website generation.

- Task `status` is `PENDING`, `COMPLETED` or `FAILED`.
- `warnings` is always present (empty by default) and lists skipped optional sources (Shared Data Contracts §3.4). A job with warnings in `PREVIEW_READY` is a success.
- When the job is `FAILED`, the response contains `error: { code, message, stage, retryable }` (Shared Data Contracts §3.3).
- A failed publish returns the job from `PUBLISHING` to `PREVIEW_READY`; it is not `FAILED`. Until a publish succeeds, the response contains the same `error` object with `stage = WEBSITE_PUBLISHING`.

The Frontend can poll this endpoint to track progress.

A job whose website the owner deleted (§3.8) answers `404 NOT_FOUND`.

### 3.3 GET /api/websites/{websiteId}/preview

**Purpose**

Retrieves the generated website draft for authenticated user preview.

**Path Parameters**

| Parameter | Type | Description |
| --- | --- | --- |
| websiteId | String | Generated website identifier |

**Processing Behavior**

1. Authenticate the user.
2. Validate website ownership.
3. Forward the request to the Website Service.
4. Retrieve the generated draft.
5. Return the draft data to the Frontend.

**Success Response — 200 OK**

The response is `WebsitePreview` (Shared Data Contracts §9.3): the stored draft (`schemaVersion`, `content`) together with `websiteId`, `profileId`, `templateId` and `status` taken from the `websites` columns.

The representation contains:

- Website identifier.
- Selected template identifier.
- Generated website content.
- Structured sections required for rendering.

The website remains unpublished, and no public subdomain is required during preview.

### 3.3a PUT /api/websites/{websiteId}/sections/{sectionId}

**Purpose**

Lets the owner edit one section of the generated draft (for example `about`, or `projects`) before publishing. Each section is saved on its own; the rest of the draft is untouched.

**Content-Type:** `application/json`

**Request Body**

`SectionUpdateRequest`: `{ "data": { ... }, "baseData": { ... } }`. `baseData` is the section's `data` as the editor loaded it. `data` replaces the whole `data` object of the section and must be valid for the section's type (Shared Data Contracts §9.4 and `contracts/schemas/website/sections`). The section `id` and `type` and the order of sections cannot be changed, and sections cannot be added or removed.

**Processing Behavior**

1. Authenticate the user and verify the CSRF token.
2. Verify website ownership.
3. Forward the request to the Website Service (`PUT /internal/websites/{websiteId}/sections/{sectionId}`, §4.1a).
4. Return the updated draft.

**Success Response — 200 OK:** `WebsitePreview`, the same body as §3.3.

**Error Responses**

- `404 NOT_FOUND`: unknown website or unknown `sectionId`.
- `409 NOT_READY`: the website has no draft yet, or its status is not `PREVIEW_READY` or `PUBLISH_FAILED` (it is generating, publishing or already published).
- `409 EDIT_CONFLICT`: the stored section matches neither `baseData` nor `data`, so it was changed since this editor loaded it. Nothing is saved; reload the preview and edit again.
- `422 VALIDATION_ERROR`: `data` is not valid for the section's type, or the edited draft no longer matches the `WebsiteDraft` schema. The error `details` name the failing fields.
- `503 SERVICE_UNAVAILABLE`: the Website Service is unreachable or answers outside its contract.

Editing is allowed only while the draft is `PREVIEW_READY` or `PUBLISH_FAILED`. It does not change the website status. Repeating the same request is safe (the section is replaced with the same value). Concurrent edits to different sections do not overwrite each other; for the same section the second one gets `409 EDIT_CONFLICT`.

### 3.4 POST /api/websites/{websiteId}/publish

**Purpose**

Publishes a generated website after explicit user approval. Publishing is asynchronous.

**Content-Type:** `application/json`

**Request Body**

```json
{
  "slug": "alex-popescu"
}
```

**Processing Behavior**

1. Authenticate the user.
2. Verify website ownership.
3. Forward the authorized request to the Website Service.
4. Validate the selected slug.
5. Reserve the slug using PostgreSQL uniqueness enforcement.
6. Set the website and job to `PUBLISHING` and queue the `website.publish.requested` event (outbox).
7. Return `202 Accepted` immediately. Rendering, upload and the `website.published` event happen afterwards in the Website Service.

The frontend polls `GET /api/jobs/{jobId}` until the job is `PUBLISHED` (the response then includes `slug` and `url`) or back to `PREVIEW_READY` after a failure.

**Success Response — 202 Accepted**

```json
{
  "websiteId": "website-456",
  "slug": "alex-popescu",
  "status": "PUBLISHING"
}
```

A repeat for the same website and slug returns `202` while `PUBLISHING`, and `200 OK { websiteId, slug, status: "PUBLISHED", url }` once published.

**Slug takeover:** a user who already owns the slug through an older website of their own may publish a newer website to it; the slug moves in one transaction and the old website becomes `UNPUBLISHED`.

**Conflict Response — 409 Conflict**

Returned (`SLUG_TAKEN`) when the requested subdomain is already assigned to another website or user. Returned (`SLUG_CONFLICT`) when the website is already published, or was published before being unpublished (§3.7), under a different slug (no renaming in version 1).

Subdomain uniqueness must be enforced through a PostgreSQL `UNIQUE` constraint.

**Publish failure**

While publishing runs, the job is `PUBLISHING`. If publishing fails after the slug was reserved (for example `PUBLISH_ASSET_ERROR`), the website becomes `PUBLISH_FAILED`, the job returns to `PREVIEW_READY`, and the failure is reported with the standard error body. Publishing has no automatic retry; it is idempotent for the same website and slug, so the frontend may repeat it.

### 3.5 POST /api/jobs/{jobId}/retry

**Purpose**

Lets the user retry a failed job once it has reached `FAILED`.

**Request:** no body.

**Valid when:** the job is `FAILED` and the stored failure has `retryable = true`. Otherwise the response is `409 Conflict` with code `JOB_NOT_RETRYABLE`.

**Processing Behavior**

1. Authenticate the user and verify job ownership.
2. Source failure (CV): reset only the failed tasks to `PENDING`, increment `job_tasks.attempt`, and re-publish the request events with the new `attempt`. The existing task rows are reused.
3. Website generation failure: move the job `FAILED → GENERATING`, ask the Website Service to reset the **same** website row `GENERATION_FAILED → GENERATING` with a fresh lease, and re-publish `profile.ready` for the same `profileId`. No second website is created.
4. Return the job status.

**Success Response — 202 Accepted:** the same body as `GET /api/jobs/{jobId}`.

Retrying a skipped optional source (a job in `PREVIEW_READY` with a warning) is not handled by this endpoint. In the MVP it would create a new job; this can be dropped from v1.

### 3.6 GET /api/websites

**Purpose**

Lists the signed-in user's websites for the "My sites" page: website identifier, status, slug and public URL when published.

**Processing Behavior**

1. Authenticate the user.
2. Ask the Website Service for the user's websites (`GET /internal/websites`, §4.4).
3. Add each website's `jobId` from the profile it was generated from, keeping only profiles that belong to the same user.
4. Return them newest first.

**Success Response — 200 OK:** `WebsiteListResponse`: `{ websites: [{ websiteId, jobId, status, templateId, slug?, url?, createdAt, updatedAt }] }`. `slug` is present once reserved. `url` is present only while `status` is `PUBLISHED`: an `UNPUBLISHED` site's address may now belong to another site. A user with no websites gets `{ "websites": [] }`. Every website status can appear; for a site still `GENERATING` the frontend follows the job through `jobId`.

**Error Response — 503 Service Unavailable:** `SERVICE_UNAVAILABLE` when the Website Service is unreachable or answers outside its contract.

### 3.7 POST /api/websites/{websiteId}/unpublish

**Purpose**

Takes a published website offline and turns it back into a draft the owner can edit and publish again.

**Request:** no body. Session and CSRF token required.

**Processing Behavior**

1. Authenticate the user and verify website ownership.
2. Forward the request to the Website Service (`POST /internal/websites/{websiteId}/unpublish`, §4.5).

**Success Response — 200 OK:** `WebsiteUnpublishResponse`: `{ websiteId, slug, status: "PREVIEW_READY" }`. The public address stops serving the site. The slug stays reserved for this website, so publishing again must use the same slug (`409 SLUG_CONFLICT` otherwise, §3.4). The owner's newer website may still take the slug over.

**Error Responses**

- `404 NOT_FOUND`: unknown website.
- `409 NOT_READY`: the website is not `PUBLISHED`, or its job has not reached `PUBLISHED` yet.
- `503 SERVICE_UNAVAILABLE`: the published files could not be removed or the Website Service is unreachable. The site keeps its status; repeating the request is safe.

### 3.8 DELETE /api/websites/{websiteId}

**Purpose**

Permanently deletes one website: its draft and, if it has published files, the public site.

**Request:** no body. Session and CSRF token required.

**Processing Behavior**

1. Authenticate the user and verify website ownership.
2. Forward the request to the Website Service (`DELETE /internal/websites/{websiteId}`, §4.6).

**Success Response — 204 No Content.** The website no longer appears in `GET /api/websites` and its slug is free. The job, the unified profile and the uploaded sources are kept (they are removed by account deletion). `GET /api/jobs/{jobId}` answers `404` for the job of a deleted website, and a deleted website whose generation had failed cannot be retried. The Website Service remembers the profile, so a `profile.ready` delivered after the deletion does not create the website again. There is no undo, so the frontend asks for confirmation first.

**Error Responses**

- `404 NOT_FOUND`: unknown website (also when it was already deleted).
- `409 NOT_READY`: the website is `GENERATING` or `PUBLISHING`.
- `503 SERVICE_UNAVAILABLE`: as in §3.7; nothing is deleted.

## 4. Internal API — Core Backend ↔ Website Service

**Base path:** `/internal`

These endpoints are accessible only to authorized backend components.

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/internal/websites` | List the acting user's websites |
| GET | `/internal/websites/{websiteId}/preview` | Retrieve generated website draft |
| PUT | `/internal/websites/{websiteId}/sections/{sectionId}` | Replace one section of the draft |
| POST | `/internal/websites/{websiteId}/publish` | Publish approved website |
| POST | `/internal/websites/{websiteId}/retry-generation` | Reset a failed generation so it can be retried |
| POST | `/internal/websites/{websiteId}/unpublish` | Take a published website offline |
| DELETE | `/internal/websites/{websiteId}` | Delete a website |

### 4.1 GET /internal/websites/{websiteId}/preview

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

**Purpose**

Retrieves the generated website draft stored by the Website Generator.

**Request**

- Path parameter: `websiteId`
- Authenticated service-to-service identity
- Authorized user context, using the agreed internal authentication mechanism

**Response — 200 OK**

Returns `WebsitePreview` (Shared Data Contracts §9.3).

The Website Service reads the draft from PostgreSQL and returns the content needed for preview.

### 4.1a PUT /internal/websites/{websiteId}/sections/{sectionId}

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

Replaces `data` of one section in `websites.draft_content`. The Website Service checks the signed actor and ownership, locks the website row, requires status `PREVIEW_READY` or `PUBLISH_FAILED`, validates the whole edited draft against the `WebsiteDraft` schema, stores it and returns `WebsitePreview`. Errors: `404 NOT_FOUND` (website or section), `409 NOT_READY`, `409 EDIT_CONFLICT`, `422 VALIDATION_ERROR`. No SQS event is sent. Core answers `503 SERVICE_UNAVAILABLE` if this service is unreachable.

### 4.2 POST /internal/websites/{websiteId}/publish

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

**Purpose**

Requests publication of an approved website using the selected subdomain.

**Request Body**

```json
{
  "slug": "alex-popescu"
}
```

**Processing Behavior**

1. Verify the authorized service request.
2. Retrieve the requested website draft.
3. Validate the requested slug.
4. Reject reserved or unavailable slugs.
5. Atomically reserve the slug in PostgreSQL.
6. Set the website to `PUBLISHING` and write `website.publish.requested` to the Website Service outbox (queue `website-publishing`).
7. Return `202 Accepted` with `{ websiteId, slug, status: "PUBLISHING" }`.

**Asynchronous continuation.** The Publisher consumes `website.publish.requested`, re-validates the draft, calls the render worker (Lambda container image), uploads the files to Amazon S3 (`index.html` last), updates publishing metadata and publishes `website.published`; on failure it publishes `website.failed` with `stage = WEBSITE_PUBLISHING`.

**Success Response — 202 Accepted**

Returns the website identifier, slug and status `PUBLISHING`. A repeat for the same website and slug returns `202` while publishing and `200` with the public URL once `PUBLISHED`.

**Conflict Response — 409 Conflict**

Returned when the selected slug is already in use.

A `202` means publication was accepted, not completed. Completion is reported through the `website.published` event and the job status.

### 4.3 POST /internal/websites/{websiteId}/retry-generation

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

Resets a website in `GENERATION_FAILED` to `GENERATING` with a fresh generation lease before Core re-publishes `profile.ready`. The normal claim path then sees a `GENERATING` row. A stale duplicate `profile.ready` that arrives later for a `GENERATION_FAILED` row is simply deleted.

Returns `200 OK`. Returns `409 Conflict` when the website is not in `GENERATION_FAILED`.

### 4.4 GET /internal/websites

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

Lists the websites of the user Core acts for, newest first. The user is the signed `X-Actor-User-Id` header, as in the other internal calls; there are no query parameters, so one user cannot ask for another user's list.

**Response — 200 OK:** `InternalWebsiteListResponse`: `{ websites: [{ websiteId, profileId, status, templateId, slug?, url?, createdAt, updatedAt }] }`, possibly empty. `slug` is present once reserved; `url` is present only while `status` is `PUBLISHED`. The Website Service does not own `jobId`; Core resolves it from `profileId` (§3.6).

### 4.5 POST /internal/websites/{websiteId}/unpublish

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

Checks the signed actor and ownership, locks the website row and requires status `PUBLISHED`. In one PostgreSQL transaction it invokes the Core-owned `core.unpublish_website` routine (job `PUBLISHED → PREVIEW_READY`), removes the published files under `{slug}/` (`index.html` first) and sets the website to `PREVIEW_READY` with `s3_path` cleared. `published_url` is kept to record that the slug was published and cannot be renamed. If removing the files fails, the transaction rolls back and the response is `503`. Returns `200` with `WebsiteUnpublishResponse`. No SQS event is sent.

### 4.6 DELETE /internal/websites/{websiteId}

**Producer / Caller:** Core Backend Service  
**Consumer:** Website Service

Checks the signed actor and ownership, locks the website row and rejects `GENERATING` and `PUBLISHING` with `409 NOT_READY`. It removes the published files under `{slug}/` when the row still holds a slug, records the profile in `website.deleted_profiles` and deletes the row. An `UNPUBLISHED` website holds no slug, so files that now belong to another website are never touched. Returns `204`. No SQS event is sent.

## 5. Authentication and Authorization

### 5.1 Public API Authentication

Users authenticate using Google or GitHub OAuth.

The Core Backend Service is responsible for establishing and validating the authenticated user identity. The session is an httpOnly, host-only cookie (`pf_session`); the GitHub analysis uses one server-side token and no user OAuth token is stored.

All protected endpoints must verify the user's authorization before accessing application resources.

### 5.2 Internal Service Authentication

Requests between the Core Backend Service and Website Service must be authenticated independently from user-facing authentication.

Internal endpoints must not trust an arbitrary user identifier supplied by an unauthenticated caller.

The implementation must ensure that only the authorized Core Backend Service can invoke internal website operations.

### 5.3 Resource Ownership

Users can only access their own processing jobs and website drafts.

The Core Backend Service validates ownership before forwarding internal requests.

The Website Service remains responsible for enforcing website publishing constraints and global slug uniqueness.

## 6. HTTP Status Codes and Error Responses

All HTTP endpoints should use consistent status codes.

| HTTP Status | Meaning |
| --- | --- |
| 200 OK | Operation completed successfully |
| 202 Accepted | Asynchronous processing job accepted |
| 400 Bad Request | Malformed request |
| 401 Unauthorized | Missing or invalid authentication |
| 403 Forbidden | Insufficient permissions |
| 404 Not Found | Requested resource does not exist or is inaccessible |
| 409 Conflict | Slug conflict or invalid resource state |
| 413 Payload Too Large | Uploaded file exceeds the configured limit |
| 415 Unsupported Media Type | Unsupported uploaded document format |
| 422 Unprocessable Content | Invalid request field values |
| 429 Too Many Requests | Request, upload or generation limit reached (`RATE_LIMITED`) |
| 500 Internal Server Error | Unexpected server failure |
| 503 Service Unavailable | Required service temporarily unavailable |

**Standard Error Response**

```json
{
  "error": {
    "code": "SLUG_TAKEN",
    "message": "The requested subdomain is unavailable.",
    "requestId": "req-123"
  }
}
```

Error codes used by the API include `SLUG_TAKEN`, `SLUG_CONFLICT`, `PUBLISH_ASSET_ERROR`, `JOB_NOT_RETRYABLE` and `RATE_LIMITED`, the generic `BAD_REQUEST` (400), `UNAUTHENTICATED` (401), `FORBIDDEN` and `CSRF_INVALID` (403), `NOT_FOUND` (404), `NOT_READY` and `EDIT_CONFLICT` (409), `FILE_TOO_LARGE` (413), `UNSUPPORTED_FILE_TYPE` (415), `VALIDATION_ERROR` (422, with an optional `details` array of `{ field, message }`), `INTERNAL_ERROR` (500) and `SERVICE_UNAVAILABLE` (503), plus the failure `errorCode` values in Shared Data Contracts §3.3. The machine-readable list is `contracts/schemas/common/error-code.schema.json`.

Error responses must not expose internal credentials, private documents, stack traces, or sensitive user information.

## 7. Validation Rules

HTTP requests must be validated before business operations are performed.

**File Upload Validation**

- Verify supported document formats.
- Enforce configured file size limits.
- Reject invalid or malformed uploads.
- Store uploaded documents in private storage.

**GitHub Input Validation**

- Accept a valid GitHub username or normalized profile URL.
- Reject malformed or unsupported input.

**Website Slug Validation**

- Accept lowercase letters, numbers, and hyphens.
- Maximum length: 63 characters.
- Reject slugs starting or ending with a hyphen.
- Reject reserved infrastructure names such as `www`, `api`, `admin`, and `app`.
- Enforce global uniqueness through PostgreSQL.

**Section Edit Validation**

- `data` must be an object that is valid for the section's type.
- Text is plain text; URLs must be `https`. The same rules as generated content apply.

**Authorization Validation**

- Verify authentication for all protected endpoints.
- Check resource ownership.
- Prevent unauthorized access to other users' jobs and websites.

## 8. Contract Ownership and Versioning

Each HTTP contract has one authoritative service owner.

| API Boundary | Contract Owner |
| --- | --- |
| Frontend → Core Backend | Core Backend Service |
| Core Backend → Website Service | Website Service |

The contract owner defines and maintains endpoint behavior, schemas, validation rules, and response semantics.

Consumers must implement integrations according to the agreed contracts.
