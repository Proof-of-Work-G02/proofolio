"""Shared transactional outbox relay for database-owning services."""

import json
import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from time import monotonic
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger(__name__)
RETRY_DELAY_SECONDS = 5


class OutboxRelay:
    """Publish pending rows, retrying failures after other rows get a turn."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        outbox_model: type[Any],
        queue_urls: Mapping[str, str],
        sqs: Any,
        after_send: Callable[[Session, Any], None] | None = None,
        *,
        before_send: Callable[[Session, Any], bool] | None = None,
    ) -> None:
        self.factory = factory
        self.outbox_model = outbox_model
        self.queue_urls = queue_urls
        self.sqs = sqs
        self.after_send = after_send
        self.before_send = before_send
        self.retry_after: dict[UUID, float] = {}

    def run_once(self) -> bool:
        """Attempt one row. True means an attempt occurred, even if it failed.

        A failed row is skipped briefly while other rows continue. A crash
        after SQS accepts a message rolls back sent_at, so a later attempt can
        safely publish it again.
        """
        row_id: UUID | None = None
        now = monotonic()
        self.retry_after = {
            row_id: until for row_id, until in self.retry_after.items() if until > now
        }
        try:
            with self.factory.begin() as db:
                query = (
                    select(self.outbox_model)
                    .where(self.outbox_model.sent_at.is_(None))
                    .order_by(self.outbox_model.created_at, self.outbox_model.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if self.retry_after:
                    query = query.where(self.outbox_model.id.notin_(self.retry_after))
                row = db.execute(query).scalar_one_or_none()
                if row is None:
                    return False
                row_id = row.id
                if self.before_send is not None and not self.before_send(db, row):
                    # The callback can commit preparation for a later send.
                    return True
                self.sqs.send_message(
                    QueueUrl=self.queue_urls[row.queue],
                    MessageBody=json.dumps(row.payload, separators=(",", ":")),
                )
                row.sent_at = datetime.now(UTC)
                if self.after_send is not None:
                    self.after_send(db, row)
        except Exception:
            if row_id is None:
                raise
            self.retry_after[row_id] = monotonic() + RETRY_DELAY_SECONDS
            logger.exception("Outbox row could not be published", extra={"outbox_id": str(row_id)})
        return True
