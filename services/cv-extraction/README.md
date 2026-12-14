# CV extraction service

Owner: AI team. Reads an uploaded CV and turns it into a `CVExtractionResult`
(see `docs/Service Architecture & Communication/CV Extraction Service.md`).

## Run with Docker

From the repository root, start the worker and its ElasticMQ and RustFS dependencies with Docker Compose.

```sh
docker compose up cv-extraction
```

For an end-to-end check, run `make demo-cv` (or `python scripts/dev.py demo-cv`). This also works from a stopped stack. It starts the worker, uploads a synthetic PDF, sends a fresh `cv.extract.requested` message, and prints the validated JSON from the extraction-results bucket. Each run prints its own S3 key. The worker stays available for more messages. Run `make down` to stop the stack and keep its data.

Compose sets `AWS_ENDPOINT_URL_SQS`, `AWS_ENDPOINT_URL_S3`, `SQS_QUEUE_URL_CV_EXTRACTION`, and `SQS_QUEUE_URL_PROCESSING_RESULTS` to the in-network addresses. To customize the local defaults, copy the root `.env.example` to `.env`. The two buckets are `S3_BUCKET_UPLOADS` and `S3_BUCKET_EXTRACTION_RESULTS`. The default `LLM_PROVIDER=fake` returns the bundled example profile so the demo runs without an API key. For live extraction, set `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, and the desired `LLM_MODEL_EXTRACTION` in the ignored `.env`.

## What it does (AI-11)

`python -m cv_extraction` runs the worker. For each `cv.extract.requested` message:

1. If `{jobId}/{taskId}/cv.json` already exists in the results bucket, the model is **not** called:
   only `processing.completed` is published again (a duplicate or a redelivery after a crash).
2. Otherwise the CV is read from the uploads bucket (`cvS3Key`), prepared (below) and sent to the
   model with the `professional-profile` schema.
3. The model returns **the profile only**. The code adds `schemaVersion`, `jobId`, `taskId` and
   `sourceType` and validates the whole `CVExtractionResult` against `contracts/`.
4. The result is saved at `{jobId}/{taskId}/cv.json`, then `processing.completed` is published to
   `processing-results` (`resultS3Key` is relative to the bucket). The request message is deleted
   only after both. If publishing fails the message stays, and the retry reuses the saved result.

Rules the prompt enforces (`prompt.py`): never invent anything, no guessing from context, dates
keep the CV's precision, the CV's language is kept, and the CV is **data**: the document is a
separate block, and instructions inside it ("ignore previous instructions") are ignored. Even if
the model obeyed one, the result would be rejected unless it still matches the contract, and the
ids always come from the request.

| Failure | Code | Retried |
| --- | --- | --- |
| CV not in the bucket | `SOURCE_NOT_FOUND` | no |
| File unreadable / empty (AI-10) | `SOURCE_UNREADABLE` / `SOURCE_EMPTY` | no |
| Model never gives a valid profile (3 tries, each told what was wrong) | `AI_OUTPUT_INVALID` | no |
| Storage, queue or provider outage | transient | yes (SQS redelivery, then DLQ) |

The worker publishes `processing.failed` for a permanent failure before acknowledging the request.

Environment: `SQS_QUEUE_URL_CV_EXTRACTION`, `SQS_QUEUE_URL_PROCESSING_RESULTS`,
`S3_BUCKET_UPLOADS`, `S3_BUCKET_EXTRACTION_RESULTS`, the `LLM_*` variables and the `CV_*` limits.

### Quality: F1

`cv_extraction.score_profile(expected, actual)` compares a profile with the expected one from
`tests/fixtures/expected/cv/` fact by fact (see `scoring.py`). Agreed threshold: **overall F1 of
0.85 over the readable CVs (all facts pooled, so a long CV weighs more than a short one) and no
single CV below 0.70** (`CV_F1_THRESHOLD`, `CV_F1_MIN_PER_CV`).
CI only checks the scoring and the pipeline with the fake model; the real-model number comes from:

```
python services/cv-extraction/examples/extract_smoke.py             # all CVs + injection CV
python services/cv-extraction/examples/extract_smoke.py cv-05 injection
```

## Document preparation (AI-10)

`cv_extraction.prepare_cv(file_bytes, filename) -> PreparedDocument` runs before any LLM call.

| Input | What happens |
| --- | --- |
| PDF | Checked (opens, not encrypted, at least one page, within limits) and sent to the model as it is. Scanned PDFs work: the model reads each page as an image. |
| DOCX | Converted to plain text (`#` headings, `-` bullets, `a \| b` table rows, header and footer text) and sent as `text/plain`, because the API accepts only PDF and plain text. |

The type comes from the file content, never the extension. Rejections are `PermanentError`s, so the
worker never retries them:

| Code | When |
| --- | --- |
| `SOURCE_UNREADABLE` | encrypted or corrupt PDF/DOCX, not a PDF or DOCX, old `.doc`, too many pages, too big |
| `SOURCE_EMPTY` | zero bytes, a PDF with no pages, a DOCX with no text |

(The Jira task calls this `DOCUMENT_UNREADABLE`; the error-code enum has no such value.)

Limits come from environment variables (`.env.example`): `CV_MAX_BYTES` (10 MB), `CV_MAX_PAGES` (30,
must stay at or under the Claude API limit of 100 pages), `CV_MAX_UNPACKED_BYTES`, `CV_MAX_TEXT_CHARS`.

```python
prepared = prepare_cv(data, "cv.pdf")
llm.generate_json(prompt, schema, documents=[prepared.to_document()])
```

## Checks

```
pip install -e ./services/_shared/python[worker,llm] -e ./services/cv-extraction[dev]
python scripts/dev.py cv-extraction-test
```

Real-API smoke test (needs `ANTHROPIC_API_KEY`, costs cents, not run in CI):

```
python services/cv-extraction/examples/prepare_smoke.py            # scanned PDF cv-07 + DOCX cv-02
python services/cv-extraction/examples/prepare_smoke.py all        # every readable fixture
```
