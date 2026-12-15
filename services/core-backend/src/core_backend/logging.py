"""JSON logs with correlation ids (Communication Standards §10 and §13, BE-23).

Field names match ``proofolio_worker.logging`` (Website Service and AI workers), so
one ``jobId`` finds a job's lines in every service. Ids come from two places:

- ``log_context(jobId=..., ...)``: set while a message or request is handled, so
  every line written inside it carries the ids;
- ``extra={...}`` on one call, which wins over the context.
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_context: ContextVar[dict[str, str]] = ContextVar("log_context", default={})

# Correlation ids (Communication Standards §10.2). userId is not logged.
CONTEXT_FIELDS = ("jobId", "taskId", "eventId", "websiteId", "profileId")
FIELDS = (
    *CONTEXT_FIELDS,
    "event",
    "eventType",
    "statusCode",
    "errorCode",
    "attempt",
    "attempts",
    "stage",
    "status",
    "sourceType",
    "outcome",
    "queue",
    "messageId",
    "receiveCount",
    "durationMs",
)


@contextmanager
def log_context(**fields: str | None) -> Iterator[None]:
    """Attach ids to every log line written inside the ``with`` block."""
    token = _context.set({**_context.get(), **{k: v for k, v in fields.items() if v}})
    try:
        yield
    finally:
        _context.reset(token)


def message_ids(body: Any) -> dict[str, str]:
    """Correlation ids and event name of an event body, best effort."""
    try:
        data = json.loads(body) if isinstance(body, str | bytes) else body
    except (ValueError, TypeError, RecursionError):  # Poison messages too.
        return {}
    if not isinstance(data, dict):
        return {}
    ids = {
        name: value
        for name in CONTEXT_FIELDS
        if isinstance(value := data.get(name), str) and value
    }
    if isinstance(data.get("event"), str):
        ids["eventType"] = data["event"]
    return ids


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": "core-backend",
            "message": record.getMessage(),
            "requestId": request_id.get(),
        }
        context = _context.get()
        for field in FIELDS:
            if field in record.__dict__:
                payload[field] = record.__dict__[field]
            elif field in context:
                payload[field] = context[field]
        return json.dumps(payload, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
