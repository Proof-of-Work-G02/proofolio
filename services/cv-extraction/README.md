# CV extraction service

Owner: AI team. Reads an uploaded CV and turns it into a `CVExtractionResult`
(see `docs/Service Architecture & Communication/CV Extraction Service.md`).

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
