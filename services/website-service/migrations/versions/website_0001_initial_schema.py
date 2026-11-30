"""Create the initial Website Service schema."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "website_0001"
down_revision = None
branch_labels = None
depends_on = None

# Contract values at this revision. Future enum changes require a new revision.
WEBSITE_STATUSES = (
    "GENERATING",
    "GENERATION_FAILED",
    "PREVIEW_READY",
    "PUBLISHING",
    "PUBLISH_FAILED",
    "PUBLISHED",
    "UNPUBLISHED",
)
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
    op.execute(sa.schema.CreateSchema("website"))
    op.create_table(
        "websites",
        sa.Column(
            "id",
            sa.UUID(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("profile_id", sa.UUID(), nullable=False),
        sa.Column("template_id", sa.Text(), nullable=False),
        sa.Column("template_version", sa.Text(), nullable=True),
        sa.Column("slug", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("draft_content", postgresql.JSONB(), nullable=True),
        sa.Column("s3_path", sa.Text(), nullable=True),
        sa.Column("published_url", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "generation_lease_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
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
        sa.PrimaryKeyConstraint("id", name="pk_websites"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["core.users.id"], name="fk_websites_user_id"
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["core.profiles.id"], name="fk_websites_profile_id"
        ),
        sa.UniqueConstraint("profile_id", name="uq_websites_profile_id"),
        sa.UniqueConstraint("slug", name="uq_websites_slug"),
        sa.CheckConstraint(
            sa.column("status").in_(WEBSITE_STATUSES),
            name="ck_websites_status",
        ),
        sa.CheckConstraint(
            sa.column("error_code").in_(ERROR_CODES),
            name="ck_websites_error_code",
        ),
        schema="website",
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
        schema="website",
    )
    op.create_index("ix_websites_user_id", "websites", ["user_id"], schema="website")
    op.create_index(
        "ix_outbox_unsent",
        "outbox",
        ["sent_at"],
        schema="website",
        postgresql_where=sa.text("sent_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("outbox", schema="website")
    op.drop_table("websites", schema="website")
    op.execute(sa.schema.DropSchema("website"))
