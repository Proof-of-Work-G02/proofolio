"""The queue handler: ``github.analyze.requested`` -> result in S3 -> ``processing.completed``."""

from __future__ import annotations

import logging
import os
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from proofolio_contracts.models import (
    ErrorCode,
    FailureStage,
    GithubAnalyzeRequested,
    ProcessingCompleted,
    SourceType,
)
from proofolio_worker import (
    EventPublisher,
    FailureReporter,
    Handler,
    PermanentError,
    Result,
    TransientError,
    extraction_result_key,
    new_event_fields,
)

from github_analysis.analyzer import GitHubAnalyzer
from github_analysis.client import GitHubClient
from github_analysis.errors import GitHubRateLimited
from github_analysis.models import GitHubUserData

log = logging.getLogger(__name__)

MAX_RETRIES = 3  # in-process retries per fetch (Failure Handling Design: base 1 s, factor 2)
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_CAP_SECONDS = 15.0
RATE_LIMIT_MAX_WAIT_SECONDS = 60.0


@dataclass(frozen=True)
class GitHubServiceConfig:
    results_queue_url: str = ""  # SQS_QUEUE_URL_PROCESSING_RESULTS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GitHubServiceConfig:
        e = os.environ if env is None else env
        return cls(results_queue_url=e["SQS_QUEUE_URL_PROCESSING_RESULTS"])


class GitHubAnalysisHandler(Handler[GithubAnalyzeRequested]):
    event_models = (GithubAnalyzeRequested,)

    def __init__(
        self,
        client: GitHubClient,
        analyzer: GitHubAnalyzer,
        publisher: EventPublisher,
        config: GitHubServiceConfig,
        *,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self._client = client
        self._analyzer = analyzer
        self._publisher = publisher
        self._config = config
        self._sleep = sleep
        self._jitter = jitter
        # GitHub is an optional source: Core turns this failure into a warning and carries on
        # with the CV. The service just reports it like any other source.
        self._failures = FailureReporter(
            publisher,
            config.results_queue_url,
            stage=FailureStage.GITHUB_ANALYSIS,
            source_type=SourceType.GITHUB,
        )

    def result_key(self, event: GithubAnalyzeRequested) -> str:
        return extraction_result_key(event.jobId, event.taskId, "github.json", event.attempt)

    def handle(self, event: GithubAnalyzeRequested) -> Result:
        data = self._fetch(event.githubUsername)
        if not data.repositories:
            raise PermanentError(
                ErrorCode.SOURCE_EMPTY, "This GitHub account has no public repositories to analyse."
            )
        result = self._analyzer.analyze(
            data, job_id=event.jobId, task_id=event.taskId, username=event.githubUsername
        )
        return Result(self.result_key(event), result)

    def _fetch(self, username: str) -> GitHubUserData:
        """Fetch with the retry rules of the design: 3 retries, backoff 1 s x2 with +-25 %
        jitter, cap 15 s; a rate limit waits ``Retry-After`` (at most 60 s) instead."""
        for attempt in range(MAX_RETRIES + 1):
            try:
                return self._client.fetch_user(username)
            except GitHubRateLimited as err:
                if attempt == MAX_RETRIES:
                    raise PermanentError(
                        ErrorCode.EXTERNAL_RATE_LIMITED, "GitHub rate limit reached."
                    ) from None
                self._sleep(min(err.retry_after_seconds, RATE_LIMIT_MAX_WAIT_SECONDS))
            except TransientError:
                if attempt == MAX_RETRIES:
                    raise  # not deleted: SQS redelivers it, then the DLQ takes over
                delay = min(BACKOFF_BASE_SECONDS * 2**attempt, BACKOFF_CAP_SECONDS)
                self._sleep(delay * (0.75 + 0.5 * self._jitter()))
        raise AssertionError("unreachable")  # pragma: no cover

    def on_result(self, event: GithubAnalyzeRequested, result_key: str, *, reused: bool) -> None:
        """Runs after the result file exists, also when it was already there (a redelivery after
        a crash): the completed event is sent again and GitHub and the model are not called."""
        completed = ProcessingCompleted(
            **new_event_fields(),
            event="processing.completed",
            jobId=event.jobId,
            taskId=event.taskId,
            sourceType=SourceType.GITHUB,
            status="COMPLETED",
            resultS3Key=result_key,
            attempt=event.attempt,
        )
        self._publisher.publish(self._config.results_queue_url, completed)

    def on_permanent_failure(
        self, event: GithubAnalyzeRequested, error: Exception, *, attempts: int = 1
    ) -> None:
        """Publish ``processing.failed`` first; the worker deletes the request message after."""
        self._failures.report(event, error, attempts=attempts)
