# Website Service

**Service Type:** Backend Microservice  
**Main Responsibility:** AI-powered website generation, preview and publishing

**Scope:** Happy Flow only

---

## 1. Purpose

The Website Service is responsible for transforming a user's unified profile into a personalized portfolio website based on a selected template.

The service integrates with an external AI provider to generate website content, allows the user to preview the generated website, and publishes the approved website to Amazon S3.

Published websites are delivered through Amazon CloudFront and made available through unique user subdomains.

**Example:** `https://username.ourdomain.com`

Each user can select a custom subdomain when publishing their website.

Subdomains must be globally unique across the platform. Two users can have the same name, but they cannot publish websites using the same subdomain.

The service contains two internal modules:

- **Website Generator**
- **Website Publisher**

---

## 2. Internal Modules

### 2.1 Website Generator Module

Responsible for generating personalized website drafts.

**Responsibilities:**

- Consume `profile.ready` events from Amazon SQS.
- Retrieve the user's unified profile from PostgreSQL.
- Retrieve the selected website template.
- Call an external AI provider to generate and adapt website content.
- Produce a website draft compatible with the selected template.
- Store the generated draft in PostgreSQL.
- Make the draft available for frontend preview.
- Publish a `website.generated` event.

**Inputs:**

- `jobId`
- `userId`
- `profileId`
- `templateId`

**Outputs:**

- Generated website draft
- `websiteId`
- Generation status

### 2.2 Website Publisher Module

Responsible for publishing approved websites under unique user subdomains.

**Responsibilities:**

- Accept signed publishing requests through the Website Service HTTP endpoint (§6.3). The outbox relay sends `website.publish.requested` to the `website-publishing` queue for the async publisher.
- Retrieve the approved website draft from PostgreSQL.
- Receive the user's selected subdomain slug.
- Validate the slug format and verify its availability.
- Reserve the unique slug using a PostgreSQL uniqueness constraint.
- Reject publication when the requested slug is already taken or reserved.
- Validate and prepare the generated website for deployment.
- Call the render worker (a Node service packaged as an AWS Lambda container image) to produce static HTML, CSS and assets.
- Upload static website files to the corresponding Amazon S3 location, with `index.html` last.
- Update website metadata, publishing status and public URL in PostgreSQL.
- Publish a `website.published` event, or `website.failed` with `stage = WEBSITE_PUBLISHING` on failure.

**Inputs:**

- `websiteId`
- `userId`
- Selected website slug

**Outputs:**

- Published website URL
- Publishing status

**Subdomain Rules:**

- Each published website must have a globally unique slug.
- Slugs contain lowercase letters, numbers and hyphens.
- Slugs cannot start or end with a hyphen.
- Slugs must be valid DNS hostname labels, with a maximum length of 63 characters.
- Reserved subdomains such as `www`, `api`, `admin` and `app` cannot be selected.
- Subdomain uniqueness is enforced at the database level.
- The slug is selected and reserved during website publishing, not during user registration.
- A user may transfer the slug of an older website they own to a newer website. The older website becomes `UNPUBLISHED`. A website in `PUBLISHING` keeps its reservation. Renaming a published slug is unsupported in version 1.
- The owner may unpublish a `PUBLISHED` website (back to `PREVIEW_READY`, files removed, slug kept) or delete a website (files and row removed). See HTTP API Contracts §4.5 and §4.6. The service needs `s3:DeleteObject` and `s3:ListBucket` on the published bucket for this.

**Example:**

Two users named Alex Popescu may select different subdomains:

- `alex-popescu.ourdomain.com`
- `alex-popescu-dev.ourdomain.com`

The user-facing application may suggest an alternative slug if the preferred one is unavailable.

---

## 3. Incoming Communication

The Website Service receives asynchronous processing messages through Amazon SQS and HTTP requests from the Core Backend Service.

| Source | Technology | Purpose |
| --- | --- | --- |
| Profile Aggregation Module | Amazon SQS (`website-generation`) | Receive `profile.ready` to start website generation |
| Core Backend Service | HTTP REST | Retrieve generated website for preview |
| Core Backend Service | HTTP REST (HMAC-signed) | Request publication of the approved website using the selected subdomain |
| Website Service outbox relay | Amazon SQS (`website-publishing`) | Deliver `website.publish.requested` to the async publisher |

**Communication Flow:**

1. The Profile Aggregation Module publishes a `profile.ready` event.
2. The Website Generator consumes the event and generates the website.
3. The Core Backend Service retrieves the generated draft for frontend preview.
4. The user reviews the generated website.
5. The user selects a preferred subdomain and chooses Publish.
6. Core checks the session, CSRF token, and ownership, then forwards the signed request to the Website Service API.
7. The API independently validates the request. Under the BE-20 proposal in §6.3, the API invokes the Core-owned `PREVIEW_READY → PUBLISHING` job transition in the same PostgreSQL transaction as slug reservation, website updates, and outbox insertion. It returns `202` after commit.
8. The Website Service outbox relay sends `website.publish.requested`. The async publisher consumes it, renders and uploads the site, and publishes `website.published` or `website.failed`.

The frontend communicates exclusively through the Core Backend API rather than accessing internal Website Service endpoints directly.

---

## 4. Outgoing Communication

| Destination | Protocol / Technology | Purpose |
| --- | --- | --- |
| PostgreSQL | SQL | Read unified profiles and store website drafts, metadata, unique slugs and publishing status |
| External AI Provider | HTTPS REST API | Generate personalized website content |
| Amazon S3 | AWS SDK / S3 API | Upload published static website files and assets |
| Amazon SQS (`processing-results`) | AWS SDK / SQS API | Send `website.generated`, `website.published` and `website.failed` events to Core Backend Service |
| Amazon SQS (`website-publishing`) | AWS SDK / SQS API | Relay `website.publish.requested` from the Website Service outbox for its async publisher (own DLQ) |
| Render worker (Lambda) | HTTP locally, Lambda invoke on AWS | Turn the approved draft into static files |

### Website Hosting & Subdomain Routing

Each published portfolio website is accessible through a unique user subdomain.

**Example:** `https://stefan-dobrincu.ourdomain.com`

The hosting infrastructure uses:

- **Amazon S3** to store published HTML, CSS, JavaScript and other assets.
- **Amazon CloudFront** to deliver published websites.
- **Wildcard DNS** to direct user subdomains to CloudFront.
- **Wildcard SSL/TLS Certificate** to provide HTTPS.
- **CloudFront Function** to route requests to the correct website files.

**Infrastructure Configuration:**

A wildcard DNS record:

`*.ourdomain.com`

directs user subdomains to the shared CloudFront distribution.

A wildcard SSL/TLS certificate covers the user subdomains.

The CloudFront distribution uses a CloudFront Function to identify the requested hostname and rewrite the URI to the corresponding S3 object.

The S3 origin remains private and is accessible to CloudFront through an appropriate origin access configuration.

**Routing Example:**

Incoming request:

```
Host: stefan-dobrincu.ourdomain.com
Path: /
```

CloudFront Function rewrites the request:

```
/stefan-dobrincu/index.html
```

For static assets:

```
Request:
https://stefan-dobrincu.ourdomain.com/assets/style.css

S3 Object:
/stefan-dobrincu/assets/style.css
```

The routing function must validate the requested hostname and enforce the correct website prefix so that requests cannot bypass subdomain isolation.

**Important Considerations:**

- All published websites share the same S3 bucket.
- All user subdomains share the same CloudFront distribution.
- A separate CloudFront distribution is not required for each user.
- A separate S3 bucket is not required for each user.
- Website visitors access the published static files without invoking the Website Service.
- The AI provider is called during website generation, not when visitors access an already published website.

---

## 5. Data Ownership

The Website Service owns website-related data in PostgreSQL and published website files in Amazon S3.

### 5.1 PostgreSQL

**Table:** `websites`

Stores website configuration, generated draft, subdomain information and publishing metadata.

| Field | Description |
| --- | --- |
| `id` | Unique website identifier |
| `user_id` | Website owner |
| `profile_id` | Associated unified profile |
| `template_id` | Selected website template |
| `template_version` | Version used to generate the draft, nullable until set |
| `slug` | Globally unique subdomain identifier |
| `status` | `GENERATING`, `GENERATION_FAILED`, `PREVIEW_READY`, `PUBLISHING`, `PUBLISH_FAILED`, `PUBLISHED`, `UNPUBLISHED` |
| `draft_content` | The generated draft's `schemaVersion` and `content` (JSONB, Shared Data Contracts §9). Nullable until generated. |
| `s3_path` | Location of published static files |
| `published_url` | Public website URL |
| `created_at` | Creation timestamp |
| `updated_at` | Last update timestamp |
| `generation_lease_expires_at` | Lease for the worker that owns generation |
| `error_code` | Last failure code |
| `error_message` | User-safe failure message |

The table columns (`id`, `profile_id`, `template_id`, `template_version`, `status`) are the single source of truth for metadata. The preview API combines these columns with the stored draft according to the shared contract.

**Slug Constraints:**

The `slug` field must have a PostgreSQL `UNIQUE` constraint.

The slug can remain unset while the website is in the preview stage. It is assigned when the user publishes the website.

The uniqueness constraint is the authoritative mechanism for preventing conflicts between simultaneous publishing requests.

Checking slug availability before publishing is not sufficient on its own, because two requests may attempt to reserve the same slug concurrently.

The publishing operation must atomically reserve the slug in PostgreSQL before uploading the corresponding website files.

A competing reservation returns a conflict. An eligible same-owner takeover transfers the slug in the same transaction.

**Example:**

| user\_id | slug | published\_url |
| --- | --- | --- |
| user-123 | stefan-dobrincu | <https://stefan-dobrincu.ourdomain.com> |
| user-456 | stefan-dev | <https://stefan-dev.ourdomain.com> |
| user-789 | maria-popescu | <https://maria-popescu.ourdomain.com> |

The Website Service reads unified profiles from PostgreSQL but does not modify profile data owned by the Core Backend Service.

### 5.2 Amazon S3

Stores the published static website files.

All published websites are stored in the same S3 bucket, using separate prefixes based on their unique slugs.

**Example Structure:**

```
published-websites/
  stefan-dobrincu/
    index.html
    assets/
      style.css
      script.js
      profile.webp

  maria-popescu/
    index.html
    assets/
      style.css
      script.js
      profile.webp
```

In this example, `published-websites` represents the S3 bucket, while each user slug represents an object prefix within that bucket.

**Published URLs:**

```
https://stefan-dobrincu.ourdomain.com

https://maria-popescu.ourdomain.com
```

CloudFront uses hostname-based routing and URI rewriting to map each subdomain to its corresponding static files.

---

## 6. Events & API Endpoints

The following interfaces describe the communication required for the Happy Flow. Exact schemas are in SQS Event Contracts and Shared Data Contracts.

### 6.1 Consumed Events

**Event:** `profile.ready`

**Producer:** Core Backend Service / Profile Aggregation Module  
**Consumer:** Website Generator Module  
**Technology:** Amazon SQS Standard  
**Queue:** `website-generation`

This event indicates that the unified profile has been created and is ready for website generation.

The Website Generator retrieves the profile from PostgreSQL using the identifier included in the message.

```json
{
  "schemaVersion": 1,
  "eventId": "550e8400-e29b-41d4-a716-446655440005",
  "event": "profile.ready",
  "occurredAt": "2026-11-17T14:32:00Z",
  "jobId": "job-456",
  "userId": "user-123",
  "profileId": "profile-456",
  "templateId": "template-001"
}
```

The message carries identifiers only, never the full profile. Repeated delivery must not create a second website for the same generation operation.

**Event:** `website.publish.requested`

**Producer:** Website Service API, through its outbox relay

**Consumer:** Website Publisher Module  
**Technology:** Amazon SQS Standard  
**Queue:** `website-publishing` (with `website-publishing-dlq`)

Triggered when a publication has been accepted and the slug reserved. The message carries `websiteId`, `jobId`, `userId` and `slug` only. The consumer re-validates the draft, renders and uploads the site, then publishes `website.published` or `website.failed`.

### 6.2 Published Events

**Event:** `website.generated`

**Producer:** Website Generator Module  
**Consumer:** Core Backend Service / Job Orchestrator  
**Technology:** Amazon SQS Standard  
**Queue:** `processing-results`

Published after successful website draft generation.

The Core Backend Service processes the event and makes the generated website available for frontend preview.

```json
{
  "schemaVersion": 1,
  "eventId": "550e8400-e29b-41d4-a716-446655440006",
  "event": "website.generated",
  "occurredAt": "2026-11-17T14:33:00Z",
  "jobId": "job-456",
  "userId": "user-123",
  "profileId": "profile-456",
  "websiteId": "website-456",
  "status": "PREVIEW_READY"
}
```

**Event:** `website.published`

**Producer:** Website Publisher Module  
**Consumer:** Core Backend Service  
**Technology:** Amazon SQS Standard  
**Queue:** `processing-results`

Published after successful website publication.

**Example Payload:**

```json
{
  "schemaVersion": 1,
  "eventId": "550e8400-e29b-41d4-a716-446655440007",
  "event": "website.published",
  "occurredAt": "2026-11-17T14:35:00Z",
  "jobId": "job-456",
  "userId": "user-123",
  "websiteId": "website-456",
  "slug": "stefan-dobrincu",
  "status": "PUBLISHED",
  "url": "https://stefan-dobrincu.ourdomain.com"
}
```

The Core Backend Service uses this information to set the job to `PUBLISHED` and make the published URL available to the Frontend.

**Event:** `website.failed`

**Producer:** Website Generator / Publisher Module  
**Consumer:** Core Backend Service / Job Orchestrator  
**Technology:** Amazon SQS Standard  
**Queue:** `processing-results`

Published when generation or publishing fails (see section 7a).

**Messaging Considerations:**

Amazon SQS Standard provides at-least-once delivery.

Message consumers must implement idempotent processing to prevent duplicate operations.

In particular, repeated `profile.ready` messages must not create multiple websites for the same generation operation.

### 6.3 Internal API Endpoints

The following endpoints are used for communication between the Core Backend Service and Website Service.

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/internal/websites` | List the acting user's websites, newest first (HTTP API Contracts §4.4) |
| `GET` | `/internal/websites/{websiteId}/preview` | Retrieve the generated website draft for preview |
| `PUT` | `/internal/websites/{websiteId}/sections/{sectionId}` | Replace one section of the draft |
| `POST` | `/internal/websites/{websiteId}/publish` | Accept publication of the approved website under the selected unique subdomain (returns `202`) |
| `POST` | `/internal/websites/{websiteId}/retry-generation` | Reset a failed generation so it can be retried |
| `POST` | `/internal/websites/{websiteId}/unpublish` | Take a published website offline, back to draft |
| `DELETE` | `/internal/websites/{websiteId}` | Delete the website and its published files |

#### GET — Website Preview

The Core Backend Service requests the generated draft using `websiteId`.

The Website Service retrieves the draft from PostgreSQL and returns it following the `WebsitePreview` schema (Shared Data Contracts §9.3). Errors use the standard `{ "error": { "code", "message", "requestId" } }` body (HTTP API Contracts §6).

The preview does not require a public subdomain.

#### POST — Publish Website

The Core Backend Service sends an authorized publishing request containing the user's selected subdomain slug.

**Example Request Body:**

```json
{
  "slug": "stefan-dobrincu"
}
```

**Accepting the request (synchronous part):**

1. Verify the HMAC signature and timestamp and use the signed actor identity. Validate the slug's format and reject reserved names.
2. Lock the candidate website and slug-holder rows, independently check website ownership, and evaluate existing publication status, draft availability, and takeover eligibility.
3. For a new attempt, use the [proposed Core-owned routine](../Database%20Architecture/Database%20Architecture.md#42-website-service-ownership) `core.begin_website_publish` in the same PostgreSQL transaction. The routine compares the job, owner, website reference, and current status to advance the job from `PREVIEW_READY` to `PUBLISHING`.
4. Reserve the slug under `UNIQUE(slug)`, including any eligible takeover, set the website to `PUBLISHING`, and write `website.publish.requested` to the Website Service outbox. Any failure rolls back the job transition, the reservation or takeover, the website updates, and the outbox insert.
5. Return `202 Accepted` after commit. The Website Service outbox relay publishes the event to `website-publishing`.

**Publishing (asynchronous part, on `website.publish.requested`):**

1. Re-validate the draft and slug reservation.
2. Call the render worker to produce the static files.
3. Upload the files to the corresponding S3 location, `index.html` last.
4. Update website metadata, status `PUBLISHED`, and public URL.
5. Publish the `website.published` event.

**Response — 202 Accepted** (HTTP API Contracts §3.4 and §4.2):

```json
{
  "websiteId": "website-456",
  "slug": "stefan-dobrincu",
  "status": "PUBLISHING"
}
```

Publishing is idempotent for the same website and slug. A repeated request returns `202` while publishing and `200` with the public URL once published. For otherwise valid requests, publishing an `UNPUBLISHED` website, or changing the slug of a website that is `PUBLISHED` or was published before being unpublished, returns `409 SLUG_CONFLICT`. Requesting a different slug while the website is `PUBLISHING` returns `409 NOT_READY`.

When publication completes, the website becomes accessible at `https://stefan-dobrincu.ourdomain.com` and the result reaches the Core Backend Service through `website.published`.

**Slug Conflict:**

If the selected slug is already taken or reserved by another user, the service rejects the request.

**Expected HTTP Status:** `409 Conflict`

```json
{
  "error": {
    "code": "SLUG_TAKEN",
    "message": "The requested subdomain is unavailable.",
    "requestId": "req-123"
  }
}
```

The user must select another available subdomain before publishing.

**Security:**

Internal endpoints are accessible only to authorized backend components.

The Core Backend Service is responsible for validating user identity and website ownership before forwarding requests.

Calls from the Core Backend are signed with HMAC service-to-service authentication. The Core Backend forwards the acting user in the `X-Actor-User-Id` header; this header is context only, not authentication, and the Website Service trusts it only from an authenticated internal caller (Communication Standards §6.6).

The proposed job transition is available to the Website Service role through an explicit `EXECUTE` grant on the Core-owned routine. `PUBLIC` execution is revoked, and the Website Service has no direct write permissions on Core tables. See [Database Architecture §11.1](../Database%20Architecture/Database%20Architecture.md#111-database-access).

The Website Service must enforce slug uniqueness independently of frontend availability checks.

---

## 7. Website Service Happy Flow

1. The Website Generator receives a `profile.ready` message from the Amazon SQS `website-generation` queue.
2. It retrieves the unified profile and selected website template.
3. It calls the external AI provider to generate personalized website content.
4. The generated website draft is stored in PostgreSQL.
5. The Website Generator sends a `website.generated` message to the Amazon SQS `processing-results` queue.
6. The Core Backend Service retrieves the website draft for frontend preview.
7. The user reviews the generated website.
8. The user selects a preferred subdomain slug.
9. The user chooses Publish.
10. Core checks the session, CSRF token, and ownership and sends the signed request to the Website Service API.
11. The API verifies the signature and actor and validates the requested slug.
12. The API checks that the signed actor owns the website and that the website is eligible to publish.
13. Under the BE-20 proposal in §6.3, the API invokes the Core-owned job transition from `PREVIEW_READY` to `PUBLISHING`, reserves the slug, sets the website to `PUBLISHING`, and inserts the outbox row in one PostgreSQL transaction. The API returns `202` after commit and the outbox relay sends `website.publish.requested`.
14. The Publisher consumes the event from the `website-publishing` queue and calls the render worker to prepare the static HTML, CSS and assets.
15. The generated files are uploaded to Amazon S3 under the corresponding slug prefix, `index.html` last.
16. The website publishing metadata, public URL and status are updated in PostgreSQL.
17. The Website Publisher sends a `website.published` message to the Amazon SQS `processing-results` queue.
18. The Core Backend Service sets the job to `PUBLISHED`; the frontend, which polls the job status, shows the published URL.
19. The website becomes accessible through Amazon CloudFront at its unique subdomain.

**Example Final URL:**

`https://stefan-dobrincu.ourdomain.com`

---

## 7a. Failure Handling

**Statuses and columns.** `websites.status` is `GENERATING`, `GENERATION_FAILED`, `PREVIEW_READY`, `PUBLISHING`, `PUBLISH_FAILED`, `PUBLISHED` or `UNPUBLISHED`. Failure-handling columns: `generation_lease_expires_at`, `error_code`, `error_message`. `UNIQUE(profile_id)` means one website per profile, and one profile per job.

**`website.failed`.** Generation failures commit the website state and an outbox event together. The consumer then deletes the request message. The relay publishes `website.failed` to `processing-results` (SQS Event Contracts §6.5).

```json
{
  "schemaVersion": 1,
  "eventId": "550e8400-e29b-41d4-a716-446655440011",
  "event": "website.failed",
  "occurredAt": "2026-11-17T14:33:00Z",
  "jobId": "job-456",
  "userId": "user-123",
  "profileId": "profile-456",
  "websiteId": "website-456",
  "stage": "WEBSITE_GENERATION",
  "errorCode": "AI_OUTPUT_INVALID",
  "errorMessage": "We could not generate a valid website draft.",
  "retryable": true,
  "attempts": 3
}
```

`websiteId` is absent when the failure happened before the row was created. A publish failure uses `stage = WEBSITE_PUBLISHING` (for example `PUBLISH_ASSET_ERROR`); the website becomes `PUBLISH_FAILED` and Core returns the job to `PREVIEW_READY`. A taken slug stays a `409 SLUG_TAKEN` HTTP response.

**Handling `profile.ready` without duplicates.**

1. Validate the message. A poison message is left unacknowledged and goes to the DLQ.
2. Verify, read-only, that the profile exists and belongs to `userId` and `jobId`. Send a mismatch to the generation DLQ before acknowledging the original.
3. Claim the generation atomically: `INSERT INTO websites (id, user_id, profile_id, template_id, status, generation_lease_expires_at) VALUES (..., 'GENERATING', now() + interval '15 min') ON CONFLICT (profile_id) DO NOTHING RETURNING id`.
4. If a row came back, this worker owns the generation. Generate and validate the draft outside a database transaction while extending visibility and renewing the lease. Verify the lease still matches and has time remaining, then commit the website outcome together with its outbox event. Delete the message after commit.
5. Otherwise lock the existing row:
   - `PREVIEW_READY`, `PUBLISHING`, `PUBLISH_FAILED`, `PUBLISHED` or `UNPUBLISHED`: generation is complete. Delete the message. The outbox relay handles result delivery.
   - `GENERATION_FAILED`: the failure was already reported. Delete the message.
   - `GENERATING` with a retry reservation: discard a delivery timestamped before the reset. A retry delivery timestamped after the reset immediately claims a full worker lease.
   - `GENERATING` with an unexpired worker lease: another worker is on it. Do **not** delete the message; set its visibility to the lease remainder.
   - `GENERATING` with an expired or unset lease: take over by setting a fresh lease while holding the row lock. Continue from step 4.

A duplicate that arrives after completion does not regenerate anything or call the LLM again. The lease is 15 minutes.

**Retry of a failed generation.** Core's outbox relay calls the signed, bodyless `POST /internal/websites/{websiteId}/retry-generation` (HTTP API Contracts §4.3). The Website Service verifies the actor and locks the existing row. An owned `GENERATION_FAILED` website moves to `GENERATING`, clears its error fields, and receives a fresh reservation lease in one transaction. The endpoint returns an empty `200` after commit, or `409 JOB_NOT_RETRYABLE` for any other website state. Core then republishes `profile.ready` for the same profile and template. No retry attempt field is added to website events.

**Publishing failures.** The publishing consumer reads `website-publishing` (with `website-publishing-dlq`). A failed publish sets the website to `PUBLISH_FAILED`, publishes `website.failed` with `stage = WEBSITE_PUBLISHING`, and Core returns the job to `PREVIEW_READY` so the user can try again. Because `index.html` is uploaded last and publishing is idempotent for the same website and slug, a repeated publish is safe.

**Retries.** External calls (the AI provider, the render worker, S3, PostgreSQL) are retried 3 times in-process (base 1 s, factor 2, jitter ±25%, cap 15 s). An LLM response that fails schema validation is retried up to 2 times, then fails as `AI_OUTPUT_INVALID`. Publishing has no automatic retry beyond that and is safe for the user to repeat for the same website and slug.

**Queue and DLQ.** The service consumes `website-generation` (visibility timeout 10 min, `maxReceiveCount` 3) with dead-letter queue `website-generation-dlq`. The Core DLQ listener marks the job and website failed with `RETRIES_EXHAUSTED` if a message lands there.

## 8. Architectural Notes

- Website Generator and Website Publisher are separate internal modules within the same deployable service.
- Website generation is asynchronous and event-driven.
- Publishing is requested through an authorized HTTP call that returns `202`, and is completed asynchronously through the `website-publishing` queue.
- Publishing requires explicit user approval.
- Subdomains are selected during publishing rather than registration.
- The user's display name and website slug are independent values.
- Each published website must have a globally unique slug.
- Slug uniqueness is guaranteed by PostgreSQL, not only by application-level availability checks.
- Reserved infrastructure subdomains cannot be used for portfolio websites.
- Generated drafts are stored in PostgreSQL.
- Published static website files are stored in Amazon S3.
- Static files are produced by a Node render worker packaged as an AWS Lambda container image.
- All user websites share one S3 bucket and one CloudFront distribution.
- Wildcard DNS and a wildcard TLS certificate support user subdomains.
- A CloudFront Function performs hostname-based routing to the correct website files.
- Public website requests are served through CloudFront without requiring execution of the Website Service.
- Amazon SQS Standard is used for asynchronous generation, publishing requests and completion events.
- SQS consumers must implement idempotent processing.
- Internal API endpoints are accessed through the Core Backend Service.
- HTTP contracts are defined in HTTP API Contracts, event payloads in SQS Event Contracts, and JSON schemas in Shared Data Contracts. Final SQL types, foreign keys across service boundaries and status constraints are finalized during Technical Design.
