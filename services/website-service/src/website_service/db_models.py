from datetime import datetime
from uuid import UUID

from proofolio_contracts.models import ErrorCode, WebsiteStatus
from proofolio_db.schema import (
    CreatedAt,
    OutboxColumns,
    UUIDPrimaryKey,
    allowed_values,
    owned_metadata,
)
from pydantic import JsonValue
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class WebsiteBase(DeclarativeBase):
    metadata = owned_metadata("website")


# Core owns these columns. Keeping the references in separate metadata lets
# Website resolve its foreign keys without treating Core tables as migration targets.
core_references = MetaData(schema="core")
core_users = Table("users", core_references, Column("id", Uuid, primary_key=True))
core_profiles = Table(
    "profiles",
    core_references,
    Column("id", Uuid, primary_key=True),
    Column("user_id", Uuid, nullable=False),
    Column("job_id", Uuid, nullable=False),
    Column("profile_data", JSONB, nullable=False),
)


class Website(UUIDPrimaryKey, CreatedAt, WebsiteBase):
    __tablename__ = "websites"
    __table_args__ = (
        UniqueConstraint("profile_id", name="uq_websites_profile_id"),
        UniqueConstraint("slug", name="uq_websites_slug"),
        allowed_values("ck_websites_status", "status", WebsiteStatus),
        allowed_values("ck_websites_error_code", "error_code", ErrorCode),
        Index("ix_websites_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey(core_users.c.id))
    profile_id: Mapped[UUID] = mapped_column(ForeignKey(core_profiles.c.id))
    template_id: Mapped[str] = mapped_column(Text)
    template_version: Mapped[str | None] = mapped_column(Text)
    slug: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    draft_content: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True)
    )
    s3_path: Mapped[str | None] = mapped_column(Text)
    published_url: Mapped[str | None] = mapped_column(Text)
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    generation_lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DeletedProfile(WebsiteBase):
    """A profile whose website the owner deleted: a late profile.ready must not recreate it."""

    __tablename__ = "deleted_profiles"

    profile_id: Mapped[UUID] = mapped_column(primary_key=True)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WebsiteOutbox(OutboxColumns, WebsiteBase):
    __tablename__ = "outbox"
