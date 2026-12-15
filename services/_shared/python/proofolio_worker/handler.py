"""The interface a service implements: only the business part."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar

from pydantic import BaseModel


def extraction_result_key(job_id: str, task_id: str, filename: str, attempt: int | None) -> str:
    """Keep first-attempt keys and isolate cached results for later attempts."""
    prefix = f"{job_id}/{task_id}"
    if attempt is not None and attempt > 1:
        prefix = f"{prefix}/attempt-{attempt}"
    return f"{prefix}/{filename}"


@dataclass(frozen=True)
class Result:
    """What a handler returns. The framework stores ``data`` as JSON at ``result_key``."""

    result_key: str  # relative to the results bucket, e.g. "job-456/task-789/cv.json"
    data: Any  # JSON-serialisable (dict from model_dump(mode="json") for pydantic results)


class Handler[E: BaseModel](ABC):
    """Subclass, set ``event_models``, implement ``result_key`` and ``handle``."""

    #: Generated contract models this handler accepts (one per event type on its queue).
    event_models: ClassVar[tuple[type[BaseModel], ...]]

    @abstractmethod
    def result_key(self, event: E) -> str:
        """Deterministic S3 key of the result. If it exists the work is skipped (idempotency)."""

    @abstractmethod
    def handle(self, event: E) -> Result:
        """Do the work once. Raise ``TransientError`` or ``PermanentError`` on failure."""

    # Hooks a service overrides to publish processing.completed / processing.failed.
    def on_result(self, event: E, result_key: str, *, reused: bool) -> None:
        """Called after the result is in S3 (``reused`` = it was already there)."""

    def on_permanent_failure(self, event: E, error: Exception, *, attempts: int = 1) -> None:
        """Called before the message is deleted after a ``PermanentError``. Publish
        ``processing.failed`` here (see ``FailureReporter``); if this raises, the message is
        kept. ``attempts`` is how many times SQS has delivered the message (AI-15)."""
