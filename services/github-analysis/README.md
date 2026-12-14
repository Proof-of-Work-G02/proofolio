# GitHub Analysis Service

Worker that reads `github.analyze.requested`, analyses the user's public repositories and writes a
`GitHubAnalysisResult` (`contracts/schemas/extraction/github-result.schema.json`). AI-13 is the
GitHub API client (`github_analysis.GitHubClient`), AI-14 the worker described next.

## Run with Docker

Copy the root `.env.example` to `.env`. Set `GITHUB_TOKEN` to a server-side token that can read public repositories. For live project summaries, set `LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY`, and the desired `LLM_MODEL_EXTRACTION`. The offline tests below replay recorded GitHub responses and supply model responses for the summarizer.

From the repository root, start the worker and its ElasticMQ and RustFS dependencies with Docker Compose.

```sh
docker compose up github-analysis
```

Compose supplies `AWS_ENDPOINT_URL_SQS`, `AWS_ENDPOINT_URL_S3`, `SQS_QUEUE_URL_GITHUB_ANALYSIS`, and `SQS_QUEUE_URL_PROCESSING_RESULTS`. Results go to `S3_BUCKET_EXTRACTION_RESULTS`. The GitHub limits below and the shared `LLM_*` settings can be overridden in the ignored `.env`. Run `make down` to stop the stack.

## The worker (AI-14)

Run it with `python -m github_analysis` (needs `SQS_QUEUE_URL_GITHUB_ANALYSIS`,
`SQS_QUEUE_URL_PROCESSING_RESULTS`, `GITHUB_TOKEN`, the LLM variables and the shared worker
variables, see `.env.example`).

1. The message `github.analyze.requested` (`jobId`, `taskId`, `userId`, `githubUsername`) is read.
   If `<jobId>/<taskId>/github.json` already exists in the results bucket, GitHub and the model
   are not called again and only `processing.completed` is sent again (duplicate-safe).
2. `GitHubClient` fetches the public repositories (limits below).
3. **Technologies are detected without the model** (`detect.py`), from a closed catalogue, each
   with evidence:
   - `OBSERVED`: a language or topic that GitHub reports (`GITHUB_METADATA`), a dependency listed
     in `package.json`, `requirements.txt`, `pyproject.toml`, `pom.xml` or `build.gradle`
     (`FILE_PATH`), or a name written in the README (`README`).
   - `INFERRED`: only suggested by a file name in the repository root (`pom.xml` suggests Maven).
   The certainty values are `OBSERVED` / `INFERRED` as in the docs and schema (the Jira text says
   confirmed / inferred).
4. **The model only writes summaries** (`summarize.py`, `extraction` model role): one call for all
   repositories returns `projectSummary` and `features` for each. The README goes in as an attached
   document, not in the prompt, and the instructions say it is data. Answers for repositories we
   did not send are dropped; text is cut to 400 / 120 characters and stripped of Markdown, HTML
   and links. The model cannot add a technology.
5. The result is validated (`validate.py`): JSON schema, and every technology must have at least
   one evidence entry that says where (a path, a reference or a URL). A result that fails is a
   bug here, reported as `INTERNAL_ERROR` without any repository text. Nothing partial is stored.
6. The result is stored at `<jobId>/<taskId>/github.json` and `processing.completed` is published
   (`sourceType = GITHUB`, same `attempt` as the request).

### Failures

GitHub is an optional source: the service only reports the failure (`processing.failed`,
`stage = GITHUB_ANALYSIS`) and Core continues from the CV. Publishing happens before the request
message is deleted.

| Case | Result |
| --- | --- |
| User does not exist | `SOURCE_NOT_FOUND` |
| No public repositories | `SOURCE_EMPTY` |
| Rate limit still active after 3 waits (`Retry-After`, at most 60 s each) | `EXTERNAL_RATE_LIMITED` |
| Model never returns valid JSON (2 output retries) | `AI_OUTPUT_INVALID` |
| GitHub 5xx or network error after 3 retries (1 s, 2 s, 4 s, +-25 %) | message is kept, SQS redelivers, then the DLQ |
| Model provider overloaded | same, redelivered |
| Our own result fails validation, or the server token is rejected | `INTERNAL_ERROR` |

The worker only uses the server `GITHUB_TOKEN`. The event carries no token.

### Limits of the analysis

- At most `GITHUB_MAX_REPOS` repositories (15, most recently pushed first), see the table below.
- Only the repository root is read: at most `GITHUB_MAX_FILES_PER_REPO` key files
  (`package.json`, `requirements.txt`, `pyproject.toml`, `Dockerfile`, `pom.xml`), each at most
  `GITHUB_MAX_FILE_BYTES`. Manifests in subfolders are not seen.
- README: the client keeps `GITHUB_MAX_README_CHARS`; the model sees the first 4000 characters of
  each README.
- A language is reported when it is the primary language or at least 5 % of the bytes. At most 4
  evidence entries are kept per technology.
- `structure` lists at most 20 names from the repository root, hidden names left out.
- At most 5 features per repository.
- Public data only. Nothing is cloned or executed.

## What the client fetches

`GitHubClient(GitHubConfig.from_env()).fetch_user("octocat")` returns `GitHubUserData`:

- the profile (login, name, bio, company, location, blog, counts),
- up to `GITHUB_MAX_REPOS` public repositories, most recently pushed first, each with description,
  primary language, languages (bytes), topics, README (cut to `GITHUB_MAX_README_CHARS`), the names
  in the repository root, and the text of the key files found in the root
  (`package.json`, `requirements.txt`, `pyproject.toml`, `Dockerfile`, `pom.xml`).

## Rules

- **One server credential.** `GITHUB_TOKEN` (a read-only fine-grained token or GitHub App
  installation token) is sent on every request. The user's own GitHub token is never used, and
  the event carries none. The token is never logged, printed or put in an error message.
- **Public data only.** Repositories that are private or disabled are dropped even if the API
  returned them.
- **Forks** are skipped unless the user starred them (first 100 starred repositories checked).
  A fork the user only contributed to is not detected; see the limits below.
- **Errors.** Unknown user: `GitHubUserNotFound`, a `PermanentError` with `SOURCE_NOT_FOUND`.
  Rate limit (HTTP 429, or 403 with `X-RateLimit-Remaining: 0`, `Retry-After` or a "rate limit"
  message): `GitHubRateLimited`, a `TransientError` with `retry_after_seconds` and
  `code = EXTERNAL_RATE_LIMITED`. HTTP 5xx and network errors: `TransientError`. A 401 or 403
  that is not a rate limit means the server token is wrong: `PermanentError(INTERNAL_ERROR)`.
  A repository whose languages, README or files are unavailable (403/404/451) is kept without them.
- **Cache.** One in-memory entry per username for `GITHUB_CACHE_TTL_SECONDS`. Failures are not cached.

## Limits (all configurable)

| Variable | Default | Meaning |
| --- | --- | --- |
| `GITHUB_TOKEN` | required | Server-side read-only credential |
| `GITHUB_API_URL` | `https://api.github.com` | API base URL |
| `GITHUB_MAX_REPOS` | 15 | Repositories analysed, most recently pushed first |
| `GITHUB_MAX_FILES_PER_REPO` | 5 | Key files downloaded per repository |
| `GITHUB_MAX_FILE_BYTES` | 100000 | A larger key file is skipped |
| `GITHUB_MAX_README_CHARS` | 20000 | README is cut to this length |
| `GITHUB_CACHE_TTL_SECONDS` | 300 | Per-username cache, 0 turns it off |
| `GITHUB_TIMEOUT_SECONDS` | 20 | Per request |

At most 500 repositories are listed (5 pages of 100) before the cap applies. Per repository the
client makes 3 requests (languages, README, root listing) plus one per key file; at the defaults
one user costs at most about `2 + pages + 15 × 8` requests, well below the 5000 per hour of an
authenticated token.
Only the repository root is read; nested manifests (for example `backend/pom.xml`) are not.

## Checks

From the repository root, in a Python >=3.12 virtual environment:

```sh
python -m pip install -e "./services/_shared/python[worker,llm,dev]" -e "./services/github-analysis[dev]"
python scripts/dev.py github-analysis-test
```

Tests replay recorded responses from `tests/recorded/` and use a fake model (no network). Manual
runs against a real public user:

```sh
GITHUB_TOKEN=... python services/github-analysis/examples/fetch_smoke.py <user>    # client only
GITHUB_TOKEN=... LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... \
    python services/github-analysis/examples/analyze_smoke.py <user>               # whole analysis
```
