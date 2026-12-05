# proofolio_llm

One small wrapper around the Claude API that returns **validated JSON** (AI-9). Services never
talk to the model directly: they call `generate_json`, so retries, cost logging, safety and model
swapping live in one place.

```python
from proofolio_llm import Document, create_llm_client, load_schema

llm = create_llm_client()  # reads the environment, see below
cv = llm.generate_json(
    prompt="Extract the profile from the attached CV.",
    schema=load_schema("extraction/cv-result"),  # a contract schema, $refs are resolved for you
    documents=[Document(pdf_bytes, name="cv.pdf")],  # PDFs go to the model as native input
    model_role="extraction",  # "extraction" = Haiku-class, "generation" = Sonnet-class
    system=LONG_SYSTEM_PROMPT,  # optional, cached by the provider
)
```

It returns a `dict` that passed the **full** contract schema, or it raises:

| Raised | When | Enum code |
|---|---|---|
| `PermanentError` | answer invalid after 1 + 2 tries, refusal | `AI_OUTPUT_INVALID` |
| `PermanentError` | answer cut off at `max_tokens` (not retried: it would be cut off again) | `AI_OUTPUT_INVALID` |
| `PermanentError` | HTTP 400 about the document (unreadable, encrypted, too many pages), HTTP 413, unsupported document type | `SOURCE_UNREADABLE` |
| `PermanentError` | any other HTTP 400 (our schema or parameter), bad key, permissions, other 4xx; the message carries the API's error type and text | `INTERNAL_ERROR` |
| `LLMTransientError` (a `TransientError`; has `.code`) | 429 after retries | `EXTERNAL_RATE_LIMITED` |
| `LLMTransientError` | 5xx, overloaded, timeout, connection after retries | `AI_PROVIDER_UNAVAILABLE` |

The same mapping, with the internal names, is in `contracts/README.md` ("Mapping internal error
names to the enum"). A worker lets `TransientError` bubble up (SQS redelivers) and reports
`PermanentError.code` in `processing.failed`.

## How it works

1. `schema` is inlined (every `$ref` resolved) into one full schema. **The answer is validated
   against it**, so every contract rule holds.
2. A simplified copy goes to the API as `output_config.format` (JSON Schema structured output).
   The API rejects keywords such as `minLength` and `pattern`, so they are stripped there (and
   mentioned in the field descriptions) but still enforced in step 1. The API also refuses
   schemas with more than 24 optional properties or 16 unions (HTTP 400). `cv-result` and
   `linkedin-result` have 43, so for those the schema is written into the prompt instead and
   `output_config` is left out. Step 1 and the retries then do all the work. Limits are config. If the API still answers
   HTTP 400 about the schema (it also has an unpublished grammar-size limit), the call is repeated
   once with the schema in the prompt.
3. Invalid answer: asked again, up to `LLM_OUTPUT_RETRIES` (2) more times, then `AI_OUTPUT_INVALID`.
4. Transient error (429, 5xx, timeout, connection): up to `LLM_MAX_ATTEMPTS` (3) tries per call,
   waiting 1 s, 2 s, 4 s... (cap 15 s, ±25 % jitter), and at least `Retry-After`
   (at most `LLM_RETRY_AFTER_MAX_SECONDS`). The SDK's own retries are **off**: this is the only
   retry layer (Failure Handling Design §4.1). Workers and queues must not add another.
5. Logging at INFO: model, role, tokens (input, output, cache read/write), estimated cost,
   latency, attempt. **Never** a prompt, document or answer. Validation errors log paths only.

## Configuration (environment, see `.env.example`)

| Variable | Default | |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `fake` = no key, no network |
| `ANTHROPIC_API_KEY` | | environment or secret manager only, never in code or logs |
| `LLM_MODEL_EXTRACTION` / `LLM_MODEL_GENERATION` | `claude-haiku-5-5` / `claude-sonnet-5-5` | model ids only come from here |
| `LLM_TIMEOUT_SECONDS`, `LLM_TIMEOUT_GENERATION_SECONDS` | 60, 180 | per call, extraction / generation |
| `LLM_SCHEMA_MAX_OPTIONAL`, `LLM_SCHEMA_MAX_UNION` | 24, 16 | API structured-output limits |
| `LLM_MAX_ATTEMPTS`, `LLM_BACKOFF_*`, `LLM_RETRY_AFTER_MAX_SECONDS`, `LLM_OUTPUT_RETRIES` | 3, 1 / 2 / 15 / 0.25, 60, 2 | retry numbers |
| `LLM_MAX_TOKENS` | 16000 | output limit per call |
| `LLM_PRICE_*` | see `.env.example` | only for the cost estimate in logs |
| `CONTRACTS_DIR` | found above this package | where `schemas/` and `examples/` are |

## Fake clients

* **`FakeLLMClient([...])`** for unit tests. Queue the answers (a `dict`, or an exception to raise);
  it records every call in `.calls` and fails the test if called more often than queued.

  ```python
  llm = FakeLLMClient([{"schemaVersion": 1, ...}, PermanentError(ErrorCode.AI_OUTPUT_INVALID, "x")])
  ```

* **`LLM_PROVIDER=fake`** (`create_llm_client()` returns `FixtureLLMClient`): deterministic, no key.
  It answers with the valid example of the requested schema (`contracts/examples/cv-result.json`
  for `extraction/cv-result`), validated like a real answer. Use it for local runs, CI and
  containers (AI-18, BE-16, KAN-11). Override the folder with `LLM_FAKE_FIXTURES_DIR`.
  **In a container, `contracts/` must be available**: copy it into the image or mount it and set
  `CONTRACTS_DIR`. The fake needs the schema's `$id`, so always load schemas with `load_schema()`.

## Manual test with the real API

One test against the real API, never run in CI (it costs a little money):

```sh
export ANTHROPIC_API_KEY=...   # PowerShell: $env:ANTHROPIC_API_KEY = "..."
python services/_shared/python/examples/llm_smoke.py            # cv-result and website-draft
python services/_shared/python/examples/llm_smoke.py cv-result  # only one
```
