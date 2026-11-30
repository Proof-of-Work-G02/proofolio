from proofolio_db.migrations import run_migrations

from core_backend.db_models import CoreBase

run_migrations(CoreBase.metadata, "alembic_version_core")
