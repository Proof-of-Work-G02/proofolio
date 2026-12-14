"""Add the job columns GET /api/jobs/{jobId} returns."""

import sqlalchemy as sa
from alembic import op

revision = "core_0002"
down_revision = "core_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("failed_retryable", sa.Boolean()), schema="core")
    op.add_column("jobs", sa.Column("slug", sa.Text()), schema="core")
    op.add_column("jobs", sa.Column("published_url", sa.Text()), schema="core")


def downgrade() -> None:
    op.drop_column("jobs", "published_url", schema="core")
    op.drop_column("jobs", "slug", schema="core")
    op.drop_column("jobs", "failed_retryable", schema="core")
