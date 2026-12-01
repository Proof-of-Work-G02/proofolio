from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy import CheckConstraint, DateTime, Index, MetaData, Text, column, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, declared_attr, mapped_column


def owned_metadata(schema: str) -> MetaData:
    return MetaData(
        schema=schema,
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
        },
    )


def allowed_values(name: str, column_name: str, values: Iterable[str]) -> CheckConstraint:
    return CheckConstraint(column(column_name).in_(list(values)), name=name)


class UUIDPrimaryKey:
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))


class CreatedAt:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxColumns(UUIDPrimaryKey, CreatedAt):
    """The row shape for both service-owned outboxes."""

    queue: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSONB(none_as_null=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @declared_attr.directive
    def __table_args__(cls) -> tuple[Index]:
        return (Index("ix_outbox_unsent", "sent_at", postgresql_where=text("sent_at IS NULL")),)
