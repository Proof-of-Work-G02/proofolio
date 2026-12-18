"""Remember which profiles had their website deleted by the owner."""

import sqlalchemy as sa
from alembic import op

revision = "website_0002"
down_revision = "website_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "deleted_profiles",
        sa.Column("profile_id", sa.UUID(), nullable=False),
        sa.Column(
            "deleted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("profile_id", name="pk_deleted_profiles"),
        schema="website",
    )


def downgrade() -> None:
    op.drop_table("deleted_profiles", schema="website")
