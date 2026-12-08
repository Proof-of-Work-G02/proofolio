"""``processing.failed``: the one way an AI service reports a permanent failure (AI-15).

Failure Handling Design §3.2 (fields), §3.4 (codes), §3.5 (publish first, then delete the
request message). The event is a generated contract model, so it cannot be sent unless it is
valid. Nothing from the document, the model output or a stack trace ever goes into it.
"""

from __future__ import annotations

import logging
from typing import Any

from proofolio_contracts.models import (
    ErrorCode,
    FailureStage,
    ProcessingFailed,
    SourceType,
)
from proofolio_worker.errors import PermanentError
from proofolio_worker.publisher import EventPublisher, new_event_fields

log = logging.getLogger("proofolio_worker")

MAX_MESSAGE_LENGTH = 500

#: Whether the user can reasonably retry as is (Failure Handling Design §3.4).
RETRYABLE: dict[ErrorCode, bool] = {
    ErrorCode.SOURCE_UNREADABLE: False,
    ErrorCode.SOURCE_NOT_FOUND: False,
    ErrorCode.SOURCE_EMPTY: False,
    ErrorCode.AI_OUTPUT_INVALID: True,
    ErrorCode.AI_PROVIDER_UNAVAILABLE: True,
    ErrorCode.EXTERNAL_RATE_LIMITED: True,
    ErrorCode.STORAGE_ERROR: True,
    ErrorCode.INTERNAL_ERROR: True,
}

#: Fixed, user-safe texts. Used for every code whose original message may come from a provider
#: or from model output, and as the fallback when a service gave no message.
DEFAULT_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.SOURCE_UNREADABLE: "The uploaded file could not be read.",
    ErrorCode.SOURCE_NOT_FOUND: "The source could not be found.",
    ErrorCode.SOURCE_EMPTY: "The source has no usable content.",
    ErrorCode.AI_OUTPUT_INVALID: "We could not turn this source into valid data. Please try again.",
    ErrorCode.AI_PROVIDER_UNAVAILABLE: "The AI service is unavailable right now. Try again later.",
    ErrorCode.EXTERNAL_RATE_LIMITED: "An external service is busy. Please try again later.",
    ErrorCode.STORAGE_ERROR: "We could not read or save your data. Please try again.",
    ErrorCode.INTERNAL_ERROR: "Something went wrong on our side. Please try again.",
}

#: Codes whose own message is trusted (written by our code about the user's file, never
#: copied from a provider or from model output).
_OWN_MESSAGE_CODES = frozenset(
    {ErrorCode.SOURCE_UNREADABLE, ErrorCode.SOURCE_NOT_FOUND, ErrorCode.SOURCE_EMPTY}
)


def failure_message(error: PermanentError) -> str:
    default = DEFAULT_MESSAGES.get(error.code, DEFAULT_MESSAGES[ErrorCode.INTERNAL_ERROR])
    if error.code in _OWN_MESSAGE_CODES and error.message.strip():
        return error.message.strip()[:MAX_MESSAGE_LENGTH]
    return default


def build_processing_failed(
    event: Any,
    error: PermanentError,
    *,
    stage: FailureStage,
    source_type: SourceType,
    attempts: int = 1,
) -> ProcessingFailed:
    """Build the failure event for a request ``event`` (needs jobId, taskId, userId, attempt).

    ``error.code`` is already an enum value (``PermanentError`` checks it), so a code outside
    the KAN-6 enum can never reach the event.
    """
    return ProcessingFailed(
        **new_event_fields(),
        event="processing.failed",
        jobId=event.jobId,
        taskId=event.taskId,
        userId=event.userId,
        sourceType=source_type,
        stage=stage,
        errorCode=error.code,
        errorMessage=failure_message(error),
        retryable=RETRYABLE.get(error.code, True),
        attempts=max(1, attempts),
        attempt=getattr(event, "attempt", None),
    )


class FailureReporter:
    """Publishes ``processing.failed``. A service builds one and calls ``report`` from its
    ``on_permanent_failure`` hook. If the send fails ``TransientError`` is raised, the worker
    keeps the request message and SQS redelivers it (publish first, then delete)."""

    def __init__(
        self,
        publisher: EventPublisher,
        queue_url: str,
        *,
        stage: FailureStage,
        source_type: SourceType,
    ) -> None:
        self._publisher = publisher
        self._queue_url = queue_url
        self._stage = stage
        self._source_type = source_type

    def report(self, event: Any, error: Exception, *, attempts: int = 1) -> None:
        if isinstance(error, PermanentError):
            permanent = error
        else:  # the worker only calls the hook with a PermanentError; be safe anyway
            permanent = PermanentError(ErrorCode.INTERNAL_ERROR)
        failed = build_processing_failed(
            event, permanent, stage=self._stage, source_type=self._source_type, attempts=attempts
        )
        self._publisher.publish(self._queue_url, failed)
