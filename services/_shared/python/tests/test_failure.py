"""AI-15: processing.failed, retry classes and what must never leak."""

import json
import logging
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from proofolio_contracts.models import (
    CvExtractRequested,
    ErrorCode,
    FailureStage,
    ProcessingFailed,
    SourceType,
)
from proofolio_llm import bundle_schema, load_schema
from proofolio_worker import (
    FailureReporter,
    Handler,
    PermanentError,
    PoisonMessageError,
    Result,
    TransientError,
    Worker,
    WorkerConfig,
    build_processing_failed,
)
from proofolio_worker.failure import DEFAULT_MESSAGES, RETRYABLE
from tests.fakes import FakeSQS, FakeStore, cv_body

SCHEMA = Draft202012Validator(bundle_schema(load_schema("events/processing.failed")))
CONFIG = WorkerConfig(queue_url="http://q/cv", service_name="test", wait_time_seconds=0)
SECRET = "SECRET-CV-TEXT-jane@example.com"


class Publisher:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, BaseModel]] = []
        self.fail = fail

    def publish(self, queue_url: str, event: BaseModel) -> None:
        if self.fail:
            raise TransientError("queue down")
        self.sent.append((queue_url, event))


class Raising(Handler[CvExtractRequested]):
    event_models = (CvExtractRequested,)

    def __init__(self, error: Exception, publisher: Publisher) -> None:
        self.error = error
        self.reporter = FailureReporter(
            publisher,
            "http://q/results",
            stage=FailureStage.CV_EXTRACTION,
            source_type=SourceType.CV,
        )

    def result_key(self, event: CvExtractRequested) -> str:
        return "k"

    def handle(self, event: CvExtractRequested) -> Result:
        raise self.error

    def on_permanent_failure(
        self, event: CvExtractRequested, error: Exception, *, attempts: int = 1
    ) -> None:
        self.reporter.report(event, error, attempts=attempts)


def run(
    error: Exception, body: str | None = None, *, fail_publish: bool = False, receives: int = 1
) -> tuple[Publisher, FakeSQS]:
    pub = Publisher(fail=fail_publish)
    sqs = FakeSQS([body or cv_body()])
    sqs.receive_count = receives
    worker = Worker(CONFIG, Raising(error, pub), sqs=sqs, store=FakeStore())
    worker.poll_once()
    return pub, sqs


def test_permanent_error_publishes_valid_event_then_deletes() -> None:
    pub, sqs = run(PermanentError(ErrorCode.SOURCE_UNREADABLE, "The PDF is encrypted."), receives=2)
    ((queue, event),) = pub.sent
    assert queue == "http://q/results" and isinstance(event, ProcessingFailed)
    SCHEMA.validate(json.loads(event.model_dump_json(exclude_none=True)))
    assert (event.userId, event.stage, event.sourceType) == (
        "user-123",
        FailureStage.CV_EXTRACTION,
        SourceType.CV,
    )
    assert (event.errorCode, event.retryable, event.attempts, event.attempt) == (
        ErrorCode.SOURCE_UNREADABLE,
        False,
        2,
        1,
    )
    assert event.errorMessage == "The PDF is encrypted."
    assert len(sqs.deleted) == 1


def test_transient_error_publishes_nothing_and_keeps_the_message() -> None:
    pub, sqs = run(TransientError("s3 timeout"))
    assert pub.sent == [] and sqs.deleted == []


@pytest.mark.parametrize("body", ["{broken", cv_body(schemaVersion=2), cv_body(jobId="")])
def test_poison_message_publishes_nothing_and_is_not_deleted(body: str) -> None:
    pub, sqs = run(PermanentError(ErrorCode.SOURCE_EMPTY), body)
    assert pub.sent == [] and sqs.deleted == []


def test_failed_failure_publish_keeps_the_message() -> None:
    pub, sqs = run(PermanentError(ErrorCode.SOURCE_EMPTY), fail_publish=True)
    assert pub.sent == [] and sqs.deleted == []


def test_code_outside_the_enum_is_rejected() -> None:
    with pytest.raises(ValueError):
        PermanentError("DOCUMENT_UNSUPPORTED", "x")


def test_every_code_has_a_retryable_flag_and_a_safe_default_where_used() -> None:
    for code in RETRYABLE:
        assert DEFAULT_MESSAGES[code]


def test_message_from_provider_or_model_never_reaches_the_event() -> None:
    err = PermanentError(ErrorCode.AI_OUTPUT_INVALID, f"model said: {SECRET}")
    event = build_processing_failed(
        CvExtractRequested.model_validate(json.loads(cv_body())),
        err,
        stage=FailureStage.CV_EXTRACTION,
        source_type=SourceType.CV,
    )
    assert SECRET not in event.model_dump_json()
    assert event.retryable is True


def test_long_own_message_is_cut_to_the_schema_limit() -> None:
    err = PermanentError(ErrorCode.SOURCE_UNREADABLE, "x" * 900)
    event = build_processing_failed(
        CvExtractRequested.model_validate(json.loads(cv_body())),
        err,
        stage=FailureStage.CV_EXTRACTION,
        source_type=SourceType.CV,
    )
    assert len(event.errorMessage) == 500


def test_no_content_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    run(PermanentError(ErrorCode.AI_OUTPUT_INVALID, f"model said {SECRET}"), cv_body())
    assert "AI_OUTPUT_INVALID" in caplog.text
    assert SECRET not in caplog.text


def test_unknown_error_type_is_reported_as_internal_error() -> None:
    event: Any = CvExtractRequested.model_validate(json.loads(cv_body()))
    pub = Publisher()
    FailureReporter(pub, "q", stage=FailureStage.CV_EXTRACTION, source_type=SourceType.CV).report(
        event, RuntimeError("boom")
    )
    assert pub.sent[0][1].errorCode is ErrorCode.INTERNAL_ERROR  # type: ignore[attr-defined]


def test_poison_error_class_exists() -> None:
    assert issubclass(PoisonMessageError, Exception)
