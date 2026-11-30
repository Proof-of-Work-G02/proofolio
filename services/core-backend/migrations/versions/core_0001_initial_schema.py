"""Create the initial Core Backend schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "core_0001"
down_revision = None
branch_labels = None
depends_on = None

# Contract values at this revision. Future enum changes require a new revision.
JOB_STATUSES = (
    "QUEUED",
    "PROCESSING",
    "AGGREGATING",
    "GENERATING",
    "PREVIEW_READY",
    "PUBLISHING",
    "PUBLISHED",
    "FAILED",
)
FAILURE_STAGES = (
    "CV_EXTRACTION",
    "GITHUB_ANALYSIS",
    "LINKEDIN_EXTRACTION",
    "WEBSITE_GENERATION",
    "WEBSITE_PUBLISHING",
)
SOURCE_TYPES = ("CV", "GITHUB", "LINKEDIN")
ERROR_CODES = (
    "SOURCE_UNREADABLE",
    "SOURCE_NOT_FOUND",
    "SOURCE_EMPTY",
    "AI_OUTPUT_INVALID",
    "AI_PROVIDER_UNAVAILABLE",
    "EXTERNAL_RATE_LIMITED",
    "STORAGE_ERROR",
    "INTERNAL_ERROR",
    "TIMEOUT",
    "RETRIES_EXHAUSTED",
    "SLUG_TAKEN",
    "SLUG_CONFLICT",
    "PUBLISH_ASSET_ERROR",
    "JOB_NOT_RETRYABLE",
    "RATE_LIMITED",
    "BAD_REQUEST",
    "UNAUTHENTICATED",
    "FORBIDDEN",
    "CSRF_INVALID",
    "NOT_FOUND",
    "NOT_READY",
    "FILE_TOO_LARGE",
    "UNSUPPORTED_FILE_TYPE",
    "VALIDATION_ERROR",
    "SERVICE_UNAVAILABLE",
)


def upgrade() -> None:
    op.execute(sa.schema.CreateSchema("core"))
    op.create_table(
        "users",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        schema="core",
    )
    op.create_table(
        "oauth_accounts",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("provider_user_id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_oauth_accounts"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.users.id"], name="fk_oauth_accounts_user_id"
        ),
        sa.UniqueConstraint(
            "provider", "provider_user_id", name="uq_oauth_accounts_provider_identity"
        ),
        sa.CheckConstraint(
            sa.column("provider").in_(("google", "github")),
            name="ck_oauth_accounts_provider",
        ),
        schema="core",
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("csrf_token", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sessions"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.users.id"], name="fk_sessions_user_id"
        ),
        schema="core",
    )
    op.create_table(
        "jobs",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("template_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "warnings",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("failed_stage", sa.Text(), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("website_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_jobs"),
        sa.ForeignKeyConstraint(["user_id"], ["core.users.id"], name="fk_jobs_user_id"),
        sa.CheckConstraint(
            sa.column("status").in_(JOB_STATUSES),
            name="ck_jobs_status",
        ),
        sa.CheckConstraint(
            sa.column("error_code").in_(ERROR_CODES),
            name="ck_jobs_error_code",
        ),
        sa.CheckConstraint(
            sa.column("failed_stage").in_(FAILURE_STAGES),
            name="ck_jobs_failed_stage",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(warnings) = 'array'",
            name="ck_jobs_warnings_array",
        ),
        schema="core",
    )
    op.create_table(
        "job_tasks",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("job_id", sa.UUID(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_job_tasks"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["core.jobs.id"], name="fk_job_tasks_job_id"
        ),
        sa.UniqueConstraint("job_id", "source_type", name="uq_job_tasks_job_source"),
        sa.CheckConstraint(
            sa.column("status").in_(("PENDING", "COMPLETED", "FAILED")),
            name="ck_job_tasks_status",
        ),
        sa.CheckConstraint(
            sa.column("source_type").in_(SOURCE_TYPES),
            name="ck_job_tasks_source_type",
        ),
        sa.CheckConstraint(
            sa.column("error_code").in_(ERROR_CODES),
            name="ck_job_tasks_error_code",
        ),
        sa.CheckConstraint("attempt >= 1", name="ck_job_tasks_attempt"),
        schema="core",
    )
    op.create_table(
        "extraction_results",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("job_task_id", sa.UUID(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("result_s3_key", sa.Text(), nullable=False),
        sa.Column("result_data", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_extraction_results"),
        sa.ForeignKeyConstraint(
            ["job_task_id"],
            ["core.job_tasks.id"],
            name="fk_extraction_results_job_task_id",
        ),
        sa.UniqueConstraint("job_task_id", name="uq_extraction_results_job_task_id"),
        sa.CheckConstraint(
            sa.column("source_type").in_(SOURCE_TYPES),
            name="ck_extraction_results_source_type",
        ),
        schema="core",
    )
    op.create_table(
        "profiles",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=False),
        sa.Column("profile_data", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_profiles"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.users.id"], name="fk_profiles_user_id"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["core.jobs.id"], name="fk_profiles_job_id"
        ),
        sa.UniqueConstraint("job_id", name="uq_profiles_job_id"),
        schema="core",
    )
    op.create_table(
        "outbox",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("queue", sa.Text(), nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_outbox"),
        schema="core",
    )
    op.create_table(
        "dlq_seen",
        sa.Column("dlq_name", sa.Text(), nullable=False),
        sa.Column("message_id", sa.Text(), nullable=False),
        sa.Column(
            "seen_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("dlq_name", "message_id", name="pk_dlq_seen"),
        schema="core",
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"], schema="core")
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"], schema="core")
    op.create_index("ix_jobs_user_id", "jobs", ["user_id"], schema="core")
    op.create_index(
        "ix_jobs_status_changed_at",
        "jobs",
        ["status", "status_changed_at"],
        schema="core",
    )
    op.create_index(
        "ix_outbox_unsent",
        "outbox",
        ["sent_at"],
        schema="core",
        postgresql_where=sa.text("sent_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("dlq_seen", schema="core")
    op.drop_table("outbox", schema="core")
    op.drop_table("profiles", schema="core")
    op.drop_table("extraction_results", schema="core")
    op.drop_table("job_tasks", schema="core")
    op.drop_table("jobs", schema="core")
    op.drop_table("sessions", schema="core")
    op.drop_table("oauth_accounts", schema="core")
    op.drop_table("users", schema="core")
    op.execute(sa.schema.DropSchema("core"))
