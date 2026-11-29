"""Error classes shared by every AI service.

``TransientError`` and ``PermanentError`` are defined here so AI-10 and AI-11 can raise them
before AI-15 adds failure-event publishing on top (Failure Handling Design §2).
"""

from __future__ import annotations

from proofolio_contracts.models import ErrorCode


class WorkerError(Exception):
    """Base class for errors the framework itself knows how to handle."""


class TransientError(WorkerError):
    """Worth retrying (S3 timeout, LLM 429/5xx, rate limit...).

    The message is not deleted, so SQS redelivers it after the visibility timeout and moves it
    to the dead-letter queue after ``maxReceiveCount`` receives.
    """


class PermanentError(WorkerError):
    """Will never succeed (unreadable PDF, GitHub user not found...).

    ``code`` must be a value of the error-code enum in ``contracts/schemas/common/error-code``.
    Anything else raises ``ValueError`` at construction, so a typo cannot reach an event.
    """

    code: ErrorCode

    def __init__(self, code: ErrorCode | str, message: str = "") -> None:
        try:
            self.code = ErrorCode(code)
        except ValueError:
            raise ValueError(f"{code!r} is not a value of the ErrorCode enum") from None
        self.message = message
        super().__init__(f"{self.code.value}: {message}" if message else self.code.value)


class PoisonMessageError(WorkerError):
    """The message itself is unusable (bad JSON, unknown schemaVersion, missing ids).

    Never acknowledged and never reported with a failure event: the ids cannot be trusted, so
    the message is left to reach the dead-letter queue (Failure Handling Design §2, §4.4).
    """
