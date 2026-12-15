"""AI-14: the worker end to end with fakes (no network, no real model)."""

from __future__ import annotations

from collections.abc import Mapping

from jsonschema import Draft202012Validator
from proofolio_contracts.models import ErrorCode, FailureStage, SourceType
from proofolio_llm import LLMTransientError, bundle_schema, load_schema
from proofolio_worker import PermanentError

from github_analysis import HttpResponse
from tests.support import (
    RESULTS,
    RESULTS_QUEUE,
    FakePublisher,
    RecordedTransport,
    Rig,
    summaries,
)

NAMES = ["portfolio-api"] + [f"app-{i:02d}" for i in range(1, 15)]
SCHEMA = Draft202012Validator(bundle_schema(load_schema("extraction/github-result")))


def test_happy_path_stores_a_valid_result_and_publishes_completed() -> None:
    rig = Rig()
    rig.llm.queue(summaries(*NAMES))
    assert rig.run() == "completed"
    stored = rig.store.get_json(RESULTS, "job-1/task-1/attempt-2/github.json")
    assert not list(SCHEMA.iter_errors(stored))
    assert stored["githubUsername"] == "example-user"
    [(queue, _)] = rig.publisher.events
    [event] = rig.publisher.completed
    assert queue == RESULTS_QUEUE
    assert event.sourceType is SourceType.GITHUB
    assert event.resultS3Key == "job-1/task-1/attempt-2/github.json" and event.attempt == 2
    assert rig.sqs.deleted


def test_only_the_server_token_is_sent_to_github() -> None:
    rig = Rig()
    rig.llm.queue(summaries(*NAMES))
    rig.run()
    auth = {h["Authorization"] for _, h in rig.transport.calls}
    assert auth == {"Bearer ghp_test_token_value_123"}


def test_a_duplicate_delivery_makes_no_new_calls() -> None:
    rig = Rig()
    rig.llm.queue(summaries(*NAMES))
    rig.run()
    calls, llm_calls = len(rig.transport.calls), len(rig.llm.calls)
    rig.publisher.events.clear()
    assert rig.run(eventId="550e8400-e29b-41d4-a716-446655440077") == "reused"
    assert len(rig.transport.calls) == calls and len(rig.llm.calls) == llm_calls
    assert len(rig.publisher.completed) == 1  # completed is sent again, nothing else


def test_unknown_user_reports_source_not_found_and_writes_nothing() -> None:
    rig = Rig()
    assert rig.run(githubUsername="nobody-here") == "failed"
    [failed] = rig.publisher.failed
    assert failed.errorCode is ErrorCode.SOURCE_NOT_FOUND
    assert failed.stage is FailureStage.GITHUB_ANALYSIS and failed.sourceType is SourceType.GITHUB
    assert failed.retryable is False and failed.userId == "user-1" and failed.attempt == 2
    assert not rig.store.objects and rig.sqs.deleted and not rig.publisher.completed


def test_an_account_without_public_repositories_is_source_empty() -> None:
    recorded = RecordedTransport.load().recorded
    repos_path = next(p for p in recorded if "/repos?" in p)
    recorded = {**recorded, repos_path: {**recorded[repos_path], "body": []}}
    rig = Rig(transport=RecordedTransport(recorded))
    assert rig.run() == "failed"
    assert rig.publisher.failed[0].errorCode is ErrorCode.SOURCE_EMPTY
    assert not rig.store.objects


def test_the_model_never_valid_reports_ai_output_invalid() -> None:
    rig = Rig()
    rig.llm.queue(PermanentError(ErrorCode.AI_OUTPUT_INVALID, "bad answer with secret text"))
    assert rig.run() == "failed"
    [failed] = rig.publisher.failed
    assert failed.errorCode is ErrorCode.AI_OUTPUT_INVALID and failed.retryable is True
    assert "secret" not in failed.errorMessage
    assert not rig.store.objects


class Flaky(RecordedTransport):
    """Answers the first ``fail_times`` requests with ``status`` and then behaves."""

    def __init__(self, status: int, fail_times: int, headers: Mapping[str, str] | None = None):
        super().__init__(RecordedTransport.load().recorded)
        self.status, self.left, self.extra = status, fail_times, dict(headers or {})

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        if self.left > 0:
            self.left -= 1
            return HttpResponse(self.status, self.extra, b'{"message": "try later"}')
        return super().__call__(url, headers, timeout)


def test_a_rate_limit_waits_retry_after_then_succeeds() -> None:
    rig = Rig(transport=Flaky(429, 1, {"retry-after": "7"}))
    rig.llm.queue(summaries(*NAMES))
    assert rig.run() == "completed"
    assert rig.sleeps == [7.0]


def test_a_rate_limit_that_does_not_clear_fails_with_external_rate_limited() -> None:
    rig = Rig(transport=Flaky(429, 99, {"retry-after": "600"}))
    assert rig.run() == "failed"
    assert rig.sleeps == [60.0, 60.0, 60.0]  # never longer than 60 s
    [failed] = rig.publisher.failed
    assert failed.errorCode is ErrorCode.EXTERNAL_RATE_LIMITED and failed.retryable is True


def test_a_server_error_is_retried_with_backoff_then_left_for_redelivery() -> None:
    rig = Rig(transport=Flaky(503, 99))
    assert rig.run() == "retry"
    assert rig.sleeps == [1.0, 2.0, 4.0]  # jitter fixed at the middle in the test
    assert not rig.publisher.events and not rig.sqs.deleted and not rig.store.objects


def test_if_the_failure_event_cannot_be_published_the_message_is_kept() -> None:
    rig = Rig(publisher=FakePublisher(fail=True))
    assert rig.run(githubUsername="nobody-here") == "retry"
    assert not rig.sqs.deleted


def test_transient_error_from_the_model_is_redelivered() -> None:
    rig = Rig()
    rig.llm.queue(LLMTransientError(ErrorCode.AI_PROVIDER_UNAVAILABLE, "overloaded"))
    assert rig.run() == "retry"
    assert not rig.store.objects and not rig.publisher.events
