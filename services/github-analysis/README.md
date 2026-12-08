# GitHub Analysis Service

AI-13 adds the GitHub API client (`github_analysis.GitHubClient`). The worker that turns this data
into `GitHubAnalysisResult` is AI-14.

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

Tests replay recorded responses from `tests/recorded/` (no network). One manual run against a
real public user is available: `GITHUB_TOKEN=... python services/github-analysis/examples/fetch_smoke.py <user>`.
