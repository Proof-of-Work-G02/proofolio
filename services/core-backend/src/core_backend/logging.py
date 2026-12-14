import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "service": "core-backend",
            "message": record.getMessage(),
            "requestId": request_id.get(),
        }
        for field in (
            "event",
            "statusCode",
            "errorCode",
            "jobId",
            "taskId",
            "eventId",
            "attempt",
            "attempts",
            "stage",
            "outcome",
            "messageId",
            "receiveCount",
        ):
            if field in record.__dict__:
                payload[field] = record.__dict__[field]
        return json.dumps(payload)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=level, handlers=[handler], force=True)
