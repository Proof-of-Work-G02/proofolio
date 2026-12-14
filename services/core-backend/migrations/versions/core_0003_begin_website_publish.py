"""Allow the Website transaction to request a Core-owned job transition."""

from alembic import op

revision = "core_0003"
down_revision = "core_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE FUNCTION core.begin_website_publish(
            job_id uuid, actor_user_id uuid, website_id uuid
        ) RETURNS boolean
        LANGUAGE sql
        SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $function$
            WITH transitioned AS (
                UPDATE core.jobs AS job
                SET status = 'PUBLISHING',
                    status_changed_at = pg_catalog.statement_timestamp(),
                    updated_at = pg_catalog.statement_timestamp()
                WHERE job.id = $1 AND job.user_id = $2 AND job.website_id = $3
                    AND job.status = 'PREVIEW_READY'
                RETURNING job.id
            )
            SELECT EXISTS (SELECT 1 FROM transitioned);
        $function$
        """
    )
    op.execute(
        "REVOKE ALL ON FUNCTION core.begin_website_publish(uuid, uuid, uuid) "
        "FROM PUBLIC"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION core.begin_website_publish(uuid, uuid, uuid)")
