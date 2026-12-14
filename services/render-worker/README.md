# Render worker

Owner: Frontend team (`FE-33`).

A small, stateless Node service that turns an approved `WebsiteDraft` into the static files the
Website Publisher uploads to `published-websites/<slug>/`. It runs the same
`@proofolio/site-renderer` as the frontend preview, so what the user approves is what goes live
(Template System Spec §6).

Contract: `contracts/openapi/render-worker-api.yaml`, `contracts/schemas/http/render-request.schema.json`,
`contracts/schemas/http/render-response.schema.json`.

## Two entry points, one render function

| Where          | Entry point                                                                                                | Auth                                                                               |
| -------------- | ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| Docker Compose | `node services/render-worker/dist/server.mjs`: `GET /health`, `POST /render` on port 8080 (host port 8010) | HMAC (`X-Service-Signature`, BE-10 scheme, 60 s window, `INTERNAL_SERVICE_SECRET`) |
| AWS Lambda     | `services/render-worker/dist/lambda.handler` (the image's default `CMD`)                                   | IAM: Lambda invoke permission for the Website Service role (KAN-10)                |

Both call `render()` in `src/render.ts`:

1. Validate the request against `RenderRequest` (the draft against the section schemas).
   Invalid: `422 VALIDATION_ERROR` with `details` per field.
2. Load `packages/templates/<templateId>/<templateVersion>/`. Unknown: `404 NOT_FOUND`.
   The request's `templateId` and `templateVersion` win; the ids inside the draft are informational.
3. Render in `publish` mode and return `assets/style.css`, then `index.html` (upload order).
   Sections the renderer skips (not listed by the template, empty, unsafe URLs, over the item
   limit) are logged as `render.section_skipped` warnings with codes only, no content.
4. Response over 6 MB, or a renderer exception: `500 PUBLISH_ASSET_ERROR`.

HTTP only: request over 6 MB `413 FILE_TOO_LARGE`, bad signature `401 UNAUTHENTICATED`, body that
is not JSON `400 BAD_REQUEST`. Every response carries `X-Request-Id`; `/render` responses carry
`X-Renderer-Version`. The Lambda result is the `RenderResponse`, or the `ErrorResponse` body on
failure (read `error.code`, since Lambda has no status code).

`rendererVersion` is the version of `@proofolio/site-renderer`, pinned by `package-lock.json`.
Templates are the immutable, versioned bundles in `packages/templates`, copied into the image.

## Run it

```sh
# Node checks (from the repository root)
python scripts/dev.py render-worker-test

# The container, HTTP mode
docker compose -f infra/compose/docker-compose.yml up -d --build --wait render-worker
curl http://localhost:8010/health

# The same image under the Lambda runtime emulator
docker run --rm -p 9000:8080 proofolio-dev-render-worker
curl -X POST http://localhost:9000/2015-03-31/functions/function/invocations \
  -d @contracts/examples/render-request.json

# Python contract test against both
cd services/website-service
RENDER_WORKER_URL=http://localhost:8010 RENDER_WORKER_LAMBDA_URL=http://localhost:9000 \
  python -m pytest tests/test_render_worker_contract.py
```

The image builds from `public.ecr.aws/lambda/nodejs:22`; pass
`--build-arg LAMBDA_BASE_IMAGE=amazon/aws-lambda-nodejs:22` to use the Docker Hub mirror.

## Tests

- `tests/golden.test.ts`: golden files per template version and fixture draft in `tests/__golden__/`.
  After an intended renderer or template change run `npm run test:update` and review the diff.
- `tests/parity.test.ts`: the `renderer-parity` check. For every template and fixture, the
  published `<body>` equals the preview `bodyHtml`, and `assets/style.css` equals `theme.css`.
- `tests/hmac.test.ts`: the shared vectors in `contracts/hmac/test-vectors.json`.
- `tests/http.test.ts`, `tests/render.test.ts`: every status code, checked against the contract schemas,
  and the Lambda handler against the HTTP entry point.

## For KAN-10 (Terraform)

Set the Lambda timeout to 10 s (the Publisher's per-call budget, Failure Handling Design) and give
only the Website Service role `lambda:InvokeFunction`. The function needs no network, database or
secrets.
