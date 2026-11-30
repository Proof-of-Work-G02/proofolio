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
