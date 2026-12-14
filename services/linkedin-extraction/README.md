# LinkedIn Extraction Service (AI-12)

Consumes `linkedin.extract.requested`, retrieves the exported LinkedIn PDF from the uploads
bucket, sends the original PDF to the shared LLM client as a native document, validates
`LinkedInExtractionResult`, stores it in the extraction-results bucket at
`{jobId}/{taskId}/linkedin.json` and publishes `processing.completed` to the results queue.
The worker acknowledges the request only after the result is stored and completion is published.
No LinkedIn scraping or HTTP endpoint is involved.

## Run with Docker

From the repository root, start the worker and its ElasticMQ and RustFS dependencies with Docker Compose.

```sh
docker compose up linkedin-extraction
```

Compose sets `AWS_ENDPOINT_URL_SQS`, `AWS_ENDPOINT_URL_S3`, `SQS_QUEUE_URL_LINKEDIN_EXTRACTION`, and `SQS_QUEUE_URL_PROCESSING_RESULTS` to the in-network addresses. It reads exported PDFs from `S3_BUCKET_UPLOADS` and writes JSON to `S3_BUCKET_EXTRACTION_RESULTS`. The default `LLM_PROVIDER=fake` uses the bundled example profile. For live extraction, copy the root `.env.example` to `.env` and set `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, and the desired `LLM_MODEL_EXTRACTION`. Run `make down` to stop the stack.

## Setup and checks

From the repository root, in a Python >=3.12 virtual environment:

```sh
python -m pip install -e "./services/_shared/python[worker,llm,dev]" -e "./services/linkedin-extraction[dev]"
python -m pytest services/linkedin-extraction/tests -v
python -m ruff check services/linkedin-extraction
```

Unit tests use the shared fake LLM and in-memory S3/SQS substitutes with the existing fixtures
and hand-made request messages. They verify the pipeline and contract, not model accuracy.
Run tests for CV and LinkedIn separately (both use a top-level `tests` package).

For actual extraction quality and document recognition, install AI-11 for its scoring utility
and run the optional smoke script with an authorized `ANTHROPIC_API_KEY`:

```sh
python -m pip install -e "./services/cv-extraction[dev]"
python services/linkedin-extraction/examples/extract_smoke.py
```

This calls the real API, costs money, and prints F1 and field paths only. It reports differences
from the original golden data and exits nonzero for any mismatch or incorrect rejection.
No key or profile values are logged. The default fixture-based `LLM_PROVIDER=fake` is not a
classifier; use queued `FakeLLMClient` responses for the offline acceptance tests.

## Failure handling

- Missing upload: `SOURCE_NOT_FOUND`.
- Invalid PDF, encrypted PDF, size/page limit (10 MiB/30 pages, as in AI-10): `SOURCE_UNREADABLE`.
- Zero bytes or no pages: `SOURCE_EMPTY`.
- Non-LinkedIn PDF: the model is instructed to return an empty canonical profile (`{}`),
  which the extractor converts to permanent `SOURCE_UNREADABLE`. This is a semantic
  classification, not cryptographic proof that a document originated from LinkedIn.
- Invalid model output: `AI_OUTPUT_INVALID`; provider/storage failures follow the shared worker.
- The worker reuses an existing result and re-publishes completion on redelivery; a repeated
  event ID in the same process does not trigger extraction again.
- As with AI-11, `processing.failed` publication is deferred to AI-15. The permanent failure
  hook logs the safe error and does not write a result or publish completion.

## Configuration and run

Use the existing project environment variables, including `SQS_QUEUE_URL_LINKEDIN_EXTRACTION`,
`SQS_QUEUE_URL_PROCESSING_RESULTS`, `S3_BUCKET_UPLOADS`, `S3_BUCKET_EXTRACTION_RESULTS`, the
shared AWS settings and `LLM_*` settings. Start with `python -m linkedin_extraction` once the
queues, buckets and LLM credentials are configured. The backend BE-12 is not needed for unit tests.

## Known fixture discrepancy / Jira clarification

- AI-12's `DOCUMENT_UNSUPPORTED` was clarified by the team to mean `SOURCE_UNREADABLE`, as
  defined in the error enum and fixture manifest. No shared contracts are changed.
- The full LinkedIn golden JSON includes certification `issuer` (`Example Learning`) and `date`
  (`2025-06`) not printed in its PDF. The extraction prompt instructs the model to omit unknown
  values. The shared golden fixture is left unchanged pending team review; the offline golden
  pipeline test uses the supplied expected JSON, and a separate test checks that absent fields
  are not inserted. The real smoke comparison may therefore report those fields as missing.

References: LinkedIn Extraction Service §§2, 5–8; Shared Data Contracts §§4, 6; SQS Event
Contracts §§4.3, 5.1, 8; Failure Handling Design; AI-10/AI-11 implementation.
