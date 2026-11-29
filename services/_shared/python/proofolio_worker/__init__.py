"""Shared queue-worker framework for the AI services (AI-7).

A service writes a ``Handler`` (the business part); ``Worker`` does the queue handling,
validation, idempotency, heartbeat and graceful shutdown.
"""

from proofolio_worker.config import S3Config, WorkerConfig
from proofolio_worker.errors import (
    PermanentError,
    PoisonMessageError,
    TransientError,
    WorkerError,
)
from proofolio_worker.handler import Handler, Result
from proofolio_worker.logging import configure_logging, log_context
from proofolio_worker.s3 import ObjectStore, S3Client
from proofolio_worker.validation import parse_event
from proofolio_worker.worker import Worker

__all__ = [
    "Handler",
    "ObjectStore",
    "PermanentError",
    "PoisonMessageError",
    "Result",
    "S3Client",
    "S3Config",
    "TransientError",
    "Worker",
    "WorkerConfig",
    "WorkerError",
    "configure_logging",
    "log_context",
    "parse_event",
]
