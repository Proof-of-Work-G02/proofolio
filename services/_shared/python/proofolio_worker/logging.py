"""Structured JSON logging with ``jobId``, ``taskId`` and ``eventId`` on every line."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

_context: ContextVar[dict[str, str]] = ContextVar("worker_log_context", default={})

# Same names as the Core Backend log fields (Communication Standards §10.2, BE-23).
CONTEXT_FIELDS = ("jobId", "taskId", "eventId", "requestId", "websiteId", "profileId")
EXTRA_FIELDS = (
    "event",
    "eventType",
    "errorCode",
    "messageId",
    "receiveCount",
    "attempt",
    "attempts",
    "stage",
    "status",
    "sourceType",
    "queue",
    "outcome",
    "statusCode",
    "durationMs",
    "outbox_id",
)


@contextmanager
def log_context(**fields: str | None) -> Iterator[None]:
    """Attach ids to every log line written inside the ``with`` block (this thread/task)."""
    token = _context.set({**_context.get(), **{k: v for k, v in fields.items() if v}})
    try:
        yield
    finally:
        _context.reset(token)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
            "message": record.getMessage(),
        }
        ctx = _context.get()
        for name in CONTEXT_FIELDS:
            if name in ctx:
                payload[name] = ctx[name]
        for name in (*CONTEXT_FIELDS, *EXTRA_FIELDS):
            if name in record.__dict__:
                payload[name] = record.__dict__[name]
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(service: str, level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(service))
    logging.basicConfig(level=level, handlers=[handler], force=True)
