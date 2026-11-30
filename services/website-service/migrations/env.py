from proofolio_db.migrations import run_migrations

from website_service.db_models import WebsiteBase

run_migrations(WebsiteBase.metadata, "alembic_version_website")
