"""Publish an event to an SQS queue (used for ``processing.completed``).

AI-11 added this for the completed event. AI-15 builds ``processing.failed`` on top of it.
The event is a generated contract model, so it cannot be sent unless it is valid.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

import boto3
from pydantic import BaseModel

from proofolio_worker.errors import TransientError

log = logging.getLogger("proofolio_worker")


class EventPublisher(Protocol):
    def publish(self, queue_url: str, event: BaseModel) -> None: ...


def new_event_fields() -> dict[str, Any]:
    """``eventId`` and ``occurredAt`` for a new emission (UTC, whole seconds, ends in ``Z``)."""
    return {
        "schemaVersion": 1,
        "eventId": uuid.uuid4(),
        "occurredAt": datetime.now(UTC).replace(microsecond=0),
    }


class SqsPublisher:
    def __init__(
        self,
        *,
        endpoint_url: str | None = None,
        region: str = "eu-central-1",
        sqs: Any = None,
    ) -> None:
        self._sqs: Any = sqs or boto3.client("sqs", endpoint_url=endpoint_url, region_name=region)

    def publish(self, queue_url: str, event: BaseModel) -> None:
        """Send ``event`` as JSON. A send failure is transient: the caller's message is kept."""
        body = event.model_dump_json(exclude_none=True)
        try:
            self._sqs.send_message(QueueUrl=queue_url, MessageBody=body)
        except Exception as err:  # noqa: BLE001 - any SQS/network problem is worth a retry
            raise TransientError(f"could not publish event: {type(err).__name__}") from None
        log.info("event published", extra={"event": getattr(event, "event", None)})
