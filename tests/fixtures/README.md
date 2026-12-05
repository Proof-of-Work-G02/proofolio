# AI test fixtures (AI-8)

Made-up inputs and the correct outputs for them, shared by the CV, LinkedIn and GitHub services and by the website generator. AI output is measured against these answers, so they have to be right and they have to stay valid.

Owner: AI team. Every person, employer, school, project, email address and phone number here is invented. **Never add real personal data.**

## What is here

| Folder / file | What it holds |
| --- | --- |
| `cv/` | 8 sample CVs: 6 readable (4 PDF + 2 DOCX) and 2 that must be rejected |
| `linkedin/` | 3 PDFs: a full profile, a minimal one, and one that is not a LinkedIn PDF |
| `github/` | Recorded GitHub REST responses for 3 users, a not-found user and two rate-limit responses |
| `expected/cv/`, `expected/linkedin/`, `expected/github/` | The correct `CVExtractionResult`, `LinkedInExtractionResult`, `GitHubAnalysisResult` for each valid input |
| `profiles/` | A sample `UnifiedProfile` and `WebsiteDraft` (Alex Popescu) for the generator, the profile aggregation (BE-15) and the site renderer (FE-28) |
| `manifest.json` | The list of every case: input, expected output or expected failure, traits. Tests should read this, not hard-code file names |
| `validate_fixtures.py` | The check that runs in `ai-ci` |
| `tools/` | The scripts that generate everything (`build_fixtures.py`, `cases.py`) |

### The cases

| Case | File | Expected |
| --- | --- | --- |
| `cv-01-alex-popescu` | PDF, one column | result (same person as `contracts/examples/cv-result.json`) |
| `cv-02-maria-ionescu` | DOCX, long, current job, certifications | result |
| `cv-03-daniel-whitfield` | PDF, **two columns** (sidebar) | result |
| `cv-04-ioana-marinescu` | PDF, **Romanian** with diacritics | result, values kept in Romanian |
| `cv-05-luca-bianchi` | PDF, **very short** | result with only the fields the CV shows |
| `cv-06-priya-raman` | DOCX with a header table, awards, volunteering | result |
| `cv-07-sofia-lindqvist-scanned` | PDF, **scanned**: a picture, no text layer | `SOURCE_UNREADABLE` |
| `cv-08-kenji-arai-encrypted` | PDF, **encrypted** (password in `manifest.json`) | `SOURCE_UNREADABLE` |
| `linkedin-01-alex-popescu-full` | LinkedIn-style PDF with every section | result |
| `linkedin-02-marcus-oyelaran-minimal` | name, headline, location, one job | result |
| `linkedin-03-not-a-linkedin-pdf` | a cafe menu | `SOURCE_UNREADABLE` |
| `github-01-alex-popescu-dev` | 2 repos (Java + Maven + Docker, Python CLI) | result |
| `github-02-maria-ionescu-example` | 2 repos (FastAPI + Docker, React + Vite) | result |
| `github-03-luca-bianchi-example` | 1 repo: no README, no description | result |
| `github-04-not-found` | 404 | `SOURCE_NOT_FOUND`, not retryable |
| `github-05-rate-limited` | 403, `x-ratelimit-remaining: 0` | `EXTERNAL_RATE_LIMITED`, retryable (after the service's retries) |
| `github-06-secondary-rate-limit` | 403 with `retry-after: 60` | `EXTERNAL_RATE_LIMITED`, retryable |

A failed case has `failure` in `manifest.json` (`stage`, `sourceType`, `errorCode`, `retryable`). The validator checks that it forms a valid `processing.failed` event.

### Using them in a test

```python
manifest = json.loads(Path("tests/fixtures/manifest.json").read_text())
for case in manifest["cv"]:
    ...  # case["input"], then case["expected"] (success) or case["failure"]
```

`ids` in the expected files (`job-cv-01`, `task-cv-01`, ...) are fixed. If your service stamps its own ids, compare only `profile` / `repositories`.

### GitHub recordings

`github/recordings.json` lists every recorded request (method, path, query) with its status, headers (no tokens) and a `bodyFile`. Build a fake HTTP transport that replays by matching method, path and query; an unrecorded request should fail the test. Recorded: user, repos list, languages, README, the git tree of the default branch, and manifest files (`requirements.txt`, `package.json`, `pom.xml`) through the contents API. If a service needs another endpoint, add a recording (see below), do not hit the real API from tests.

## How expected outputs were decided

These are judgments, so the AI team should review them once.

- **Nothing is invented.** Unknown fields are omitted, never empty or guessed (Shared Data Contracts §4.8). `cv-05` has only a name, email, one job without dates and three skills.
- **Dates keep the CV's precision**: `2024` stays `2024`, `Jul 2026` becomes `2026-07`. A job with no end date and "Present" is `isCurrent: true` with no `endDate`.
- **Text keeps the CV's language** (Romanian stays Romanian). Headings are not copied into values.
- **GitHub `technologies`**:
  - the repository's `primaryLanguage` is `OBSERVED` with `GITHUB_METADATA` evidence;
  - a library or tool named in a manifest (`requirements.txt`, `package.json`) is `OBSERVED` with `FILE_PATH` evidence;
  - a technology the README names explicitly adds a `README` evidence entry (`README.md#heading-anchor`);
  - a technology suggested only by a file name (`pom.xml`, `docker-compose.yml`, `style.css`) is `INFERRED`.
  - Secondary languages from the languages endpoint are not listed.
- Forks and archived repositories do not appear; the docs do not say how to treat them, so no fixture covers them yet.

## Adding a case

1. Install the tools: `pip install -r tests/fixtures/tools/requirements-build.txt`.
2. Edit `tests/fixtures/tools/cases.py`:
   - **CV**: add a profile dictionary (copy one) and an entry in `CVS` with `layout` (`single_column`, `two_column`, `short`, `docx_classic`, `docx_table`, `scanned`, `encrypted`), `lang` (`en` or `ro`), `outcome` (`SUCCESS` or `FAILED` with `failure`) and `traits`. A new layout means a new function in `build_fixtures.py`.
   - **LinkedIn**: add to `LINKEDIN`.
   - **GitHub**: add a user to `GITHUB_USERS` (repos with `languages`, `tree`, `files`, `readme`, and the `expected` analysis). For a new failure response add it in `build_github()` and the manifest block in `main()`.
3. Run `python tests/fixtures/tools/build_fixtures.py`. It rewrites everything (output is stable, so the git diff shows only real changes).
4. Run `python scripts/dev.py fixtures-validate` (or `make fixtures-validate`). Fix what it reports.
5. Open the new PDF or DOCX and look at it. Check the expected JSON by reading it against the document, not against the script.
6. Commit the generated files and the script changes together.

Do not edit generated files by hand: the next run overwrites them. If the schema in `contracts/` changes, rerun the build and fix `cases.py`.

### Rules for synthetic data

- Emails only on `example.com`, `example.org` or `example.net`.
- Phone numbers only in `+40 700 000 0xx`.
- Invent names, companies and schools; add `Demo` or `Example` to company names so they cannot be mistaken for real ones.
- GitHub logins end in `-example` (or use `alex-popescu-dev`, already in the contract examples) and responses carry no email and no token.
- No real photos, addresses or CV text copied from a real person.

## What the validator checks

`python scripts/dev.py fixtures-validate` (in `ai-ci`, path-filtered on `tests/fixtures/**` and `contracts/**`):

1. Every expected JSON validates against its schema in `contracts/schemas/` (`cv-result`, `linkedin-result`, `github-result`, `unified-profile`, `website-draft`).
2. Every file is in `manifest.json` and every manifest path exists; each failure forms a valid `processing.failed` event.
3. The encrypted PDF is encrypted, the scanned PDF has no text layer, the other inputs are readable, and each expected name, email, company, school, skill and project appears in the input text.
4. GitHub recordings are complete and agree with the expected results (URLs, file paths, README anchors).
5. No email outside the allowed domains and no phone number outside the allowed range.

## Notes and open questions

- **Scanned CVs.** The docs say a CV "scanned without text" is `SOURCE_UNREADABLE` (CV Extraction Service, failure events; Failure Handling Design §2), so `cv-07` expects a rejection. The profile it would produce with OCR is in `expected/cv/cv-07-sofia-lindqvist-scanned.if-readable.json` (valid against the schema, not required of the service). If the team adds OCR or vision input, change the manifest to a success.
- **Not a LinkedIn PDF.** No dedicated error code exists, so `SOURCE_UNREADABLE` is used.
- The Romanian CV uses the bundled DejaVu Sans font (`tools/fonts/`, free licence in the same folder) because the standard PDF fonts cannot draw ă, ș, ț.
