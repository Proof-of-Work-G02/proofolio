from alembic import context
from sqlalchemy import URL, Connection, MetaData, create_engine, make_url
from sqlalchemy.pool import NullPool

from proofolio_db.config import DatabaseSettings


def psycopg_url(dsn: str) -> URL:
    url = make_url(dsn)
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
        return url.set(drivername="postgresql+psycopg")
    raise ValueError("Use a PostgreSQL URL with the psycopg driver")


def run_migrations(metadata: MetaData, version_table: str) -> None:
    url = psycopg_url(str(DatabaseSettings().database_url))

    def include_name(name: str | None, type_: str, _parent_names: object) -> bool:
        return type_ != "schema" or name == metadata.schema

    def migrate(connection: Connection | None = None) -> None:
        context.configure(
            connection=connection,
            url=url,
            version_table=version_table,
            version_table_schema="public",
            include_schemas=True,
            include_name=include_name,
            target_metadata=metadata,
            literal_binds=connection is None,
        )
        with context.begin_transaction():
            context.run_migrations()

    if context.is_offline_mode():
        migrate()
        return

    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        migrate(connection)
