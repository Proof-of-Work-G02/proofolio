"""Errors raised by ``proofolio_llm``.

Only values of the error-code enum (``contracts/schemas/common/error-code``) leave this package.
The mapping from provider situations to enum codes lives in ONE table, ``contracts/README.md``
("Mapping internal error names to the enum"); ``classify()`` in ``anthropic_client.py``
implements exactly that table.

* ``PermanentError`` (from AI-7): will never succeed. The worker reports it and deletes the message.
* ``LLMTransientError``: the provider kept failing through our in-process retries. It is a
  ``TransientError`` (SQS redelivers) that also carries the enum ``code`` to report if the queue
  gives up (AI-15).
"""

from __future__ import annotations

from proofolio_contracts.models import ErrorCode
from proofolio_worker.errors import PermanentError, TransientError

__all__ = ["LLMTransientError", "PermanentError", "TransientError", "permanent"]


class LLMTransientError(TransientError):
    code: ErrorCode

    def __init__(self, code: ErrorCode, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code.value}: {message}" if message else code.value)


def permanent(code: ErrorCode, message: str) -> PermanentError:
    return PermanentError(code, message)
