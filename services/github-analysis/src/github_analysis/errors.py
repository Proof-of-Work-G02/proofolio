"""Errors of the GitHub client, built on the shared worker errors."""

from __future__ import annotations

from proofolio_contracts.models import ErrorCode
from proofolio_worker import PermanentError, TransientError


class GitHubRateLimited(TransientError):
    """GitHub refused the request because of a rate limit.

    Carries the wait time. When retries run out the failure code is ``EXTERNAL_RATE_LIMITED``
    (``code``), which the worker uses when it reports the failure.
    """

    code = ErrorCode.EXTERNAL_RATE_LIMITED

    def __init__(self, retry_after_seconds: float) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            f"{self.code.value}: GitHub rate limit reached, retry in {retry_after_seconds:.0f} s"
        )


class GitHubUserNotFound(PermanentError):
    def __init__(self, username: str) -> None:
        super().__init__(ErrorCode.SOURCE_NOT_FOUND, f"GitHub user {username!r} does not exist.")
