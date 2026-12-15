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
from proofolio_worker.failure import FailureReporter, build_processing_failed
from proofolio_worker.handler import Handler, Result, extraction_result_key
from proofolio_worker.logging import configure_logging, log_context
from proofolio_worker.publisher import EventPublisher, SqsPublisher, new_event_fields
from proofolio_worker.s3 import ObjectNotFound, ObjectStore, S3Client
from proofolio_worker.validation import parse_event
from proofolio_worker.worker import Worker

__all__ = [
    "FailureReporter",
    "EventPublisher",
    "Handler",
    "ObjectNotFound",
    "ObjectStore",
    "PermanentError",
    "PoisonMessageError",
    "Result",
    "S3Client",
    "S3Config",
    "SqsPublisher",
    "TransientError",
    "Worker",
    "WorkerConfig",
    "WorkerError",
    "build_processing_failed",
    "configure_logging",
    "extraction_result_key",
    "log_context",
    "new_event_fields",
    "parse_event",
]
