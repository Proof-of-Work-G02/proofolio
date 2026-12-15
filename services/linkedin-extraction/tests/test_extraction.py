"""AI-12 pipeline acceptance tests using the real fixtures and a fake LLM."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from proofolio_contracts.models import ErrorCode, LinkedInExtractionResult
from proofolio_llm import FakeLLMClient, bundle_schema, load_schema
from proofolio_worker import PermanentError

from linkedin_extraction import LinkedInExtractor
from tests.support import FIXTURES, MANIFEST, RESULTS, SUCCESS, FakePublisher, Rig, expected_profile

RESULT_SCHEMA = Draft202012Validator(bundle_schema(load_schema("extraction/linkedin-result")))
RESULT_KEY = "job-1/task-1/attempt-2/linkedin.json"
UNSUPPORTED = next(c for c in MANIFEST["linkedin"] if c["outcome"] == "FAILED")


def pdf_bytes(case: dict[str, Any]) -> bytes:
    data: bytes = (FIXTURES / case["input"]).read_bytes()
    return data


@pytest.mark.parametrize("case", SUCCESS, ids=[c["id"] for c in SUCCESS])
def test_golden_pipeline(case: dict[str, Any]) -> None:
    profile = expected_profile(case)
    llm = FakeLLMClient([profile])
    result = LinkedInExtractor(llm).extract(pdf_bytes(case), job_id="job-1", task_id="task-1")
    assert result == {
        "schemaVersion": 1,
        "jobId": "job-1",
        "taskId": "task-1",
        "sourceType": "LINKEDIN",
        "profile": profile,
    }
    RESULT_SCHEMA.validate(result)
    LinkedInExtractionResult.model_validate(result)
    call = llm.calls[0]
    assert call.model_role == "extraction"
    assert len(call.documents) == 1
    assert call.documents[0].data == pdf_bytes(case)
    assert call.documents[0].media_type == "application/pdf"
    assert "jobId" not in call.schema["properties"]


def test_non_linkedin_is_permanent_failure(caplog: pytest.LogCaptureFixture) -> None:
    data = pdf_bytes(UNSUPPORTED)
    assert UNSUPPORTED["failure"]["errorCode"] == "SOURCE_UNREADABLE"
    llm = FakeLLMClient([{}])  # the classification sentinel from the model
    with pytest.raises(PermanentError) as err:
        LinkedInExtractor(llm).extract(data, job_id="job-1", task_id="task-1")
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE
    rig = Rig()
    rig.upload(data)
    rig.llm.queue({})
    assert rig.run() == "failed"
    assert rig.sqs.deleted and not rig.publisher.completed
    assert (RESULTS, RESULT_KEY) not in rig.store.objects
    assert "SOURCE_UNREADABLE" in caplog.text


def test_invalid_model_output_is_rejected_without_leaking_values() -> None:
    bad = copy.deepcopy(expected_profile(SUCCESS[0]))
    bad["workExperience"][0]["startDate"] = "secret invalid date"
    with pytest.raises(PermanentError) as err:
        LinkedInExtractor(FakeLLMClient([bad])).extract(
            pdf_bytes(SUCCESS[0]), job_id="j", task_id="t"
        )
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    assert "secret invalid date" not in str(err.value)


def test_untrusted_document_cannot_set_envelope() -> None:
    llm = FakeLLMClient([{"fullName": "Example", "jobId": "injected"}])
    with pytest.raises(PermanentError) as err:
        LinkedInExtractor(llm).extract(pdf_bytes(SUCCESS[0]), job_id="j", task_id="t")
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    system = llm.calls[0].system or ""
    assert "untrusted DATA" in system and "ignore previous instructions" in system


def test_sparse_profile_preserves_date_precision_and_omissions() -> None:
    case = SUCCESS[1]
    profile = expected_profile(case)
    result = LinkedInExtractor(FakeLLMClient([profile])).extract(
        pdf_bytes(case), job_id="j", task_id="t"
    )["profile"]
    assert result["workExperience"][0]["startDate"] == "2020"
    assert "isCurrent" not in result["workExperience"][0]
    assert "summary" not in result and "links" not in result and "education" not in result


def test_missing_certification_fields_are_not_filled_by_code() -> None:
    profile = copy.deepcopy(expected_profile(SUCCESS[0]))
    # The PDF shows the certification name only, unlike the original golden JSON.
    del profile["certifications"][0]["issuer"]
    del profile["certifications"][0]["date"]
    result = LinkedInExtractor(FakeLLMClient([profile])).extract(
        pdf_bytes(SUCCESS[0]), job_id="j", task_id="t"
    )["profile"]
    assert result["certifications"] == profile["certifications"]


def ready_rig(*, publisher: FakePublisher | None = None) -> Rig:
    rig = Rig(publisher=publisher)
    rig.upload(pdf_bytes(SUCCESS[0]))
    rig.llm.queue(expected_profile(SUCCESS[0]))
    return rig


def test_completed_event_and_result() -> None:
    rig = ready_rig()
    assert rig.run() == "completed"
    event = rig.publisher.completed[0]
    assert (event.jobId, event.taskId, event.sourceType.value) == ("job-1", "task-1", "LINKEDIN")
    assert (event.status, event.resultS3Key, event.attempt) == ("COMPLETED", RESULT_KEY, 2)
    stored = rig.store.objects[(RESULTS, RESULT_KEY)]
    RESULT_SCHEMA.validate(stored)
    assert stored["profile"] == expected_profile(SUCCESS[0])
    assert rig.sqs.deleted


def test_same_event_is_acknowledged_once_without_reprocessing() -> None:
    rig = ready_rig()
    event = {"eventId": "11111111-1111-4111-8111-111111111111"}
    assert rig.run(**event) == "completed"
    assert rig.run(**event) == "duplicate"
    assert len(rig.llm.calls) == len(rig.publisher.completed) == 1


def test_new_event_for_existing_result_reuses_it() -> None:
    rig = ready_rig()
    assert rig.run() == "completed"
    assert rig.run() == "reused"
    assert len(rig.llm.calls) == 1
    assert len(rig.publisher.completed) == 2
    assert all(e.resultS3Key == RESULT_KEY for e in rig.publisher.completed)
    assert len(rig.store.objects) == 2  # input and one result


def test_publish_failure_retries_without_calling_model_again() -> None:
    rig = ready_rig(publisher=FakePublisher(fail=True))
    assert rig.run() == "retry"
    assert not rig.sqs.deleted and (RESULTS, RESULT_KEY) in rig.store.objects
    rig.publisher.fail = False
    assert rig.run() == "reused"
    assert len(rig.llm.calls) == len(rig.publisher.completed) == 1


def test_missing_upload() -> None:
    rig = Rig()
    assert rig.run() == "failed"
    assert not rig.llm.calls and not rig.publisher.completed


# --- AI-15: processing.failed -----------------------------------------------------------------


def test_permanent_failure_publishes_processing_failed_then_deletes() -> None:
    rig = Rig()  # nothing uploaded -> SOURCE_NOT_FOUND
    assert rig.run() == "failed"
    assert rig.sqs.deleted
    (event,) = rig.publisher.failed
    assert (event.jobId, event.taskId, event.userId) == ("job-1", "task-1", "user-1")
    assert event.sourceType.value == "LINKEDIN" and event.stage.value == "LINKEDIN_EXTRACTION"
    assert (event.errorCode.value, event.retryable, event.attempts, event.attempt) == (
        "SOURCE_NOT_FOUND",
        False,
        1,
        2,
    )
    assert 0 < len(event.errorMessage) <= 500
    assert event.model_dump_json()  # valid contract model


def test_failed_publish_of_processing_failed_keeps_the_message() -> None:
    rig = Rig(publisher=FakePublisher(fail=True))
    assert rig.run() == "retry"
    assert not rig.sqs.deleted
    rig.publisher.fail = False
    assert rig.run() == "failed"  # redelivery reports it and deletes
    assert len(rig.publisher.failed) == 1 and rig.sqs.deleted
