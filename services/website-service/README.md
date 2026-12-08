# Website Service

The database package owns `website.websites` and `website.outbox`.
`public.alembic_version_website` tracks its Alembic history. The foreign keys to
`core.users` and `core.profiles` require Core migrations to run first. Roll back
Website before Core.

Install both service packages, set `DATABASE_URL`, and apply or roll back the
migrations from the repository root using the
[local database guide](../../infra/README.md#database-migrations). The same guide
shows how to run the PostgreSQL migration tests in PowerShell.

Website generation can create a row before a draft or a template version exists.
Once available, the stored draft consists of `schemaVersion` and `content` from
`WebsiteDraft`. The row holds the identifiers, template information, and status.
`slug` stays nullable through the draft lifecycle and becomes NULL again when a
new website takes over the slug.

## Website Generator (AI-16)

The Website Service intake calls the installed Python package with a validated
`UnifiedProfile` and `TemplateManifest`.

```python
from website_generator import generate_draft

draft = generate_draft(profile, manifest)
```

Set `CONTRACTS_DIR` to the repository's `contracts/` folder when running from an
installed package. The generator uses the shared `LLM_*` environment and
`ANTHROPIC_API_KEY` with the generation model role. Pass `llm=` to reuse a client
or to supply a fake in tests.

The generator takes section order, supported sections, and `maxItems` from the
manifest. It supplies the section structure and factual fields to the model as
untrusted JSON. The shared LLM client validates the response and handles retries.
If the model still fails, the generator returns a validated draft built directly
from the profile. A profile that cannot fill the required template sections
raises `AI_OUTPUT_INVALID`.

Run `python scripts/dev.py backend-test` from the repository root to verify the
generator with the Classic and Minimal manifest fixtures.
