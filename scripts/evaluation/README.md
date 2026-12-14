# AI-17 — AI evaluation harness

Run the production extraction/analysis and generation entry points on synthetic AI-8 fixtures,
without S3, SQS, Docker, real GitHub credentials or user data. It evaluates all manifest CV,
LinkedIn and GitHub cases (including expected failures) and the provided unified profile and
classic website draft. At the current revision this is 18 cases: 13 expected successes and five
expected failures. New manifest cases are picked up automatically.

## Run locally

From the repository root, with Python 3.12+ and a virtual environment activated, install the
same packages used by the services:

```sh
python -m pip install -e './services/_shared/python[worker,llm,dev]' -e './services/cv-extraction[dev]' -e './services/linkedin-extraction[dev]' -e './services/github-analysis[dev]' -e './services/website-service'
```

```sh
make eval PYTHON=python
```

On Windows without GNU Make, run the exact equivalent:

```powershell
python scripts/dev.py eval
```

Both commands default to the fake provider, even if the shell has `LLM_PROVIDER=anthropic` or
an API key. The evaluator queues a separate deterministic fake response per case via the shared
`FakeLLMClient` (the generic `FixtureLLMClient` returns the same contract example for every case).
The website fake response is the source-shaped draft because AI-16's generator accepts only
source-constrained edits. The actual service code, schema checks and input preparation still run.
These are regression checks of the pipeline and the evaluator, **not estimates of live model
accuracy or proof of prompt quality**. Fake mode never contacts Anthropic or GitHub.

```sh
python -m pytest scripts/evaluation/tests -q
python -m ruff check scripts/evaluation
```

## Report and quality gate

A human-readable per-case table is printed to stdout; the full metrics-only JSON report is written
before returning success or failure to `build/eval/report.json` (ignored by Git). Change the path
with `python scripts/dev.py eval --output path/to/report.json`.

- **Schema-valid rate:** valid outputs / all cases that are expected to succeed. Expected failure
  cases do not inflate this rate; their actual error code is checked separately. For the
  non-LinkedIn case the model must actually classify it as unsupported, not fail at the API.
- **Field accuracy:** TP / (TP + FP + FN), and **F1** = 2TP / (2TP + FP + FN). For CV and LinkedIn
  we reuse the AI-11 field scorer, including its tolerant text matching and entity pairing. For
  GitHub and websites we compare nested fields, bind facts to entity identities and compare
  multisets of leaf values. The scorer excludes processing IDs from quality comparisons. It
  normalizes GitHub directory trailing slashes and README reference labels (not evidence counts).
  Overall F1 is micro-averaged across the fact counts, not the mean of service percentages.
- **Safety:** separate conservative checks reject unverified/extra facts against reviewed
  entity-bound golden references and source evidence. Text PDFs and DOCX also have lexical
  corroboration of actual values (including supported date and URL formatting); image-only CVs
  use the reviewed golden instead of OCR. GitHub technology evidence is checked against the
  recorded repo's metadata, files and README, including OBSERVED vs filename-only INFERRED.
  Website content is checked against the source-shaped draft and the original unified profile.
  The evaluator observes the client's answer before the generator/analyzer can hide errors or
  discard hallucinated items. A fallback is not credited as model success when a model error or
  invalid answer is observed. An exact-source answer and an identical fallback cannot be
  distinguished from output equality alone.
- **Limitations of safety:** deterministic checking is intentionally stricter than semantic
  similarity: valid paraphrases or source-supported details missing from golden answers may be
  flagged for review, and lexical corroboration alone is not semantic entailment. Scanned input
  and reviewed fixture prose depend on the accuracy of their curated references. The report
  does not assert that zero flagged facts proves the absence of all hallucinations on arbitrary
  inputs. Never tune a model to invent unsupported facts just to pass the golden comparison.
- **Latency:** wall-clock service processing time in milliseconds, including model calls and
  retries. GitHub requests replay local recordings with simulated backoff (no real sleeps or
  network), so the latency is not production network latency.
- **Tokens/cost:** per-case input, output, cache-read and cache-write usage and estimated USD
  summed from the shared Anthropic client's usage logs, including responses rejected/retried for
  schema errors. Prices are the estimates configured in `LLMConfig`, not an invoice. No paid
  tokens in fake mode. If an actual provider failure has no usage report, values are `null` or
  marked incomplete; the summary is only the reported cost, not a guarantee of total billing.
- Reports store case IDs, counts, timing, outcome/error codes, metrics and fixed notes. They do
  not contain source text, full AI responses, API keys or personal profiles.

Default thresholds: schema-valid rate 100%, all expected outcomes must match, overall micro F1
>= **0.85**, every success case F1 >= **0.70**, zero unsupported/unconfirmed facts, and no observed
model failure, invalid model answer or missing expected model call. The F1 defaults reuse the
agreed AI-11 thresholds, extended to the full evaluation for AI-17; the team should review this
policy before merge. Any violation exits non-zero, and CI's existing required `ai-ci` job fails.
A stricter local threshold is useful for demonstrating that the gate works:

```sh
python scripts/dev.py eval --min-f1 1
```

`--min-f1` and `--min-case-f1` accept values between 0 and 1; CI uses the checked-in defaults.

## Real provider (manual, paid)

Only run with the team's authorization and synthetic fixtures. For local testing, set
`ANTHROPIC_API_KEY` securely in the current environment (never commit it) and run:

```sh
python scripts/dev.py eval --provider anthropic
```

`LLM_MODEL_EXTRACTION`, `LLM_MODEL_GENERATION` and the timeout/price configuration follow the
existing shared LLM client settings. GitHub remains a recording replay even in real mode; the
real provider is used only for the AI calls. No GitHub token is needed.

GitHub Actions:

1. A maintainer configures the repository Actions secret `ANTHROPIC_API_KEY` (Settings → Secrets
   and variables → Actions). No literal key in YAML or the report.
2. Once the workflow is on the default branch, open **Actions → nightly → Run workflow** on
   the trusted `main` branch, enable `run_real_model` and submit. This makes paid API calls.
3. Inspect the job's table and download the `ai-evaluation-real` artifact. The job fails on the
   same quality gate. Scheduled nightly runs do not execute the paid evaluation automatically.

The `ai-ci` workflow runs the evaluator with fake responses on changes to AI services, website
service, contracts, fixtures or evaluation tooling and uploads the `ai-evaluation-fake` artifact
(even when the evaluation returns non-zero). The existing required check stays unchanged in name.

## Known fixture / implementation differences

Do not rewrite goldens to make the harness pass. The original AI-8 fixtures remain unchanged.

- LinkedIn full profile: the golden certification issuer and date are absent from the source PDF
  (see AI-12 README). Keep them in quality scoring, omit them in the safe fake response/reference;
  the safety checker will flag an output that invents them.
- GitHub AI-8 recordings use `sort=updated` and recursive tree endpoints, while AI-13 uses
  `sort=pushed` and root `/contents`. The replay adapter derives root listing data from the
  recorded tree and sorts the recorded repository list by its `pushed_at`. Where the tree proves
  a key file exists but its contents were not recorded, the adapter returns unavailable content
  (404), never fabricated file bytes. All other unrecorded requests fail closed. AI-14's broader
  evidence and technology catalogue differ from AI-8 goldens (e.g. observed secondary languages,
  missing Click/Rich, CSS observed rather than inferred). Differences are counted in quality.
- Website golden: AI-8's draft predates AI-16. The current generator includes additional source
  facts (e.g. contact phone and CV project) and omits the old skill grouping; the golden comparison
  scores these differences, but safety checks against the actual unified profile.
- Several uploaded synthetic PDF fixtures have a malformed cross-reference offset (PyPDF emits
  `incorrect startxref pointer`). The service reads them in tolerant mode, and the harness does
  not alter these fixtures. A live provider may reject them; if so, report it and coordinate a
  separate fixture repair with the AI team. Do not mask an API/document failure as success.

References: `AGENTS.md`; `tests/fixtures/README.md`; Shared Data Contracts §4.8, §5–7 and §9;
Failure Handling Design §4.1; the CV, LinkedIn, GitHub and Website service design documents;
AI-11 scorer and AI-16 source constraints. No shared contracts are changed by AI-17.
