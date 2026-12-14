from datetime import datetime
from uuid import UUID

from proofolio_contracts.models import (
    ErrorCode,
    FailureStage,
    JobStatus,
    SourceType,
    TaskStatus,
)
from proofolio_db.schema import (
    CreatedAt,
    OutboxColumns,
    UUIDPrimaryKey,
    allowed_values,
    owned_metadata,
)
from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class CoreBase(DeclarativeBase):
    metadata = owned_metadata("core")


class User(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)


class OAuthAccount(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "oauth_accounts"
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_user_id", name="uq_oauth_accounts_provider_identity"
        ),
        allowed_values("ck_oauth_accounts_provider", "provider", ("google", "github")),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("core.users.id"))
    provider: Mapped[str] = mapped_column(Text)
    provider_user_id: Mapped[str] = mapped_column(Text)


class SessionRecord(CreatedAt, CoreBase):
    __tablename__ = "sessions"
    __table_args__ = (
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_expires_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("core.users.id"))
    csrf_token: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Job(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "jobs"
    __table_args__ = (
        allowed_values("ck_jobs_status", "status", JobStatus),
        allowed_values("ck_jobs_error_code", "error_code", ErrorCode),
        allowed_values("ck_jobs_failed_stage", "failed_stage", FailureStage),
        CheckConstraint(
            "jsonb_typeof(warnings) = 'array'", name="ck_jobs_warnings_array"
        ),
        Index("ix_jobs_user_id", "user_id"),
        Index("ix_jobs_status_changed_at", "status", "status_changed_at"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("core.users.id"))
    template_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    warnings: Mapped[list[dict[str, JsonValue]]] = mapped_column(
        JSONB(none_as_null=True), server_default=text("'[]'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    failed_stage: Mapped[str | None] = mapped_column(Text)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Set from Website Service events without making Core depend on Website DDL.
    website_id: Mapped[UUID | None]
    failed_retryable: Mapped[bool | None]
    # Copied from website.published, so status reads stay inside the core schema.
    slug: Mapped[str | None] = mapped_column(Text)
    published_url: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class JobTask(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "job_tasks"
    __table_args__ = (
        UniqueConstraint("job_id", "source_type", name="uq_job_tasks_job_source"),
        allowed_values("ck_job_tasks_source_type", "source_type", SourceType),
        allowed_values("ck_job_tasks_status", "status", TaskStatus),
        allowed_values("ck_job_tasks_error_code", "error_code", ErrorCode),
        CheckConstraint("attempt >= 1", name="ck_job_tasks_attempt"),
    )

    job_id: Mapped[UUID] = mapped_column(ForeignKey("core.jobs.id"))
    source_type: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    attempt: Mapped[int] = mapped_column(server_default=text("1"))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExtractionResult(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "extraction_results"
    __table_args__ = (
        UniqueConstraint("job_task_id", name="uq_extraction_results_job_task_id"),
        allowed_values("ck_extraction_results_source_type", "source_type", SourceType),
    )

    job_task_id: Mapped[UUID] = mapped_column(ForeignKey("core.job_tasks.id"))
    source_type: Mapped[str] = mapped_column(Text)
    result_s3_key: Mapped[str] = mapped_column(Text)
    result_data: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSONB(none_as_null=True)
    )


class Profile(UUIDPrimaryKey, CreatedAt, CoreBase):
    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("job_id", name="uq_profiles_job_id"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("core.users.id"))
    job_id: Mapped[UUID] = mapped_column(ForeignKey("core.jobs.id"))
    profile_data: Mapped[dict[str, JsonValue]] = mapped_column(JSONB(none_as_null=True))


class CoreOutbox(OutboxColumns, CoreBase):
    __tablename__ = "outbox"


class DlqSeen(CoreBase):
    __tablename__ = "dlq_seen"

    dlq_name: Mapped[str] = mapped_column(Text, primary_key=True)
    message_id: Mapped[str] = mapped_column(Text, primary_key=True)
    seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
