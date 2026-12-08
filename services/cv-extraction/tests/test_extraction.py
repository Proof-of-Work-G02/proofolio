"""AI-11 acceptance tests, with the fake model: valid output, F1, duplicates, injection."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from proofolio_contracts.models import CVExtractionResult, ErrorCode
from proofolio_llm import FakeLLMClient, bundle_schema, load_schema
from proofolio_worker import PermanentError

from cv_extraction import CvExtractor, micro_f1, score_profile
from cv_extraction.testing import INJECTION_NAME, INJECTION_TEXT, make_injection_cv
from tests.support import (
    FIXTURES,
    MANIFEST,
    RESULTS,
    SUCCESS,
    FakePublisher,
    Rig,
    expected_profile,
)

RESULT_SCHEMA = Draft202012Validator(bundle_schema(load_schema("extraction/cv-result")))


def cv_bytes(case: dict[str, Any]) -> bytes:
    data: bytes = (FIXTURES / case["input"]).read_bytes()
    return data


# --- output is valid and complete --------------------------------------------------------------


@pytest.mark.parametrize("case", SUCCESS, ids=[c["id"] for c in SUCCESS])
def test_result_validates_and_scores_one_when_the_model_is_right(case: dict[str, Any]) -> None:
    profile = expected_profile(case)
    llm = FakeLLMClient([profile])
    result = CvExtractor(llm).extract(cv_bytes(case), job_id="job-9", task_id="task-9")
    assert not list(RESULT_SCHEMA.iter_errors(result))
    CVExtractionResult.model_validate(result)  # the generated contract model agrees
    assert (result["jobId"], result["taskId"], result["sourceType"]) == ("job-9", "task-9", "CV")
    assert score_profile(profile, result["profile"]).f1 == 1.0


def test_model_is_asked_for_the_profile_only_and_the_envelope_is_added_in_code() -> None:
    case = SUCCESS[0]
    llm = FakeLLMClient([expected_profile(case)])
    CvExtractor(llm).extract(cv_bytes(case), job_id="j", task_id="t")
    call = llm.calls[0]
    assert set(call.schema["properties"]) >= {"fullName", "workExperience"}
    assert "jobId" not in call.schema["properties"]  # no envelope for the model to forget
    assert call.model_role == "extraction" and call.system
    assert len(call.documents) == 1


def test_invalid_profile_from_the_model_is_rejected_with_a_safe_message() -> None:
    case = SUCCESS[0]
    bad = copy.deepcopy(expected_profile(case))
    bad["workExperience"][0]["startDate"] = "Sometime in July 2026"  # not YYYY[-MM[-DD]]
    with pytest.raises(PermanentError) as err:
        CvExtractor(FakeLLMClient([bad])).extract(cv_bytes(case), job_id="j", task_id="t")
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    assert "Sometime" not in str(err.value)  # paths only, never CV values


def test_f1_report_over_the_fixtures_is_computed_and_printable() -> None:
    """The pipeline gives the same numbers the smoke script prints."""
    scores = []
    for case in SUCCESS:
        profile = expected_profile(case)
        scores.append(
            score_profile(
                profile,
                CvExtractor(FakeLLMClient([profile])).extract(
                    cv_bytes(case), job_id="j", task_id="t"
                )["profile"],
            )
        )
    assert len(scores) == len(SUCCESS) == 6
    assert micro_f1(scores) == 1.0


# --- scoring itself ----------------------------------------------------------------------------


def test_scoring_counts_missing_wrong_and_extra_facts() -> None:
    want = expected_profile(SUCCESS[1])  # cv-02, has jobs, skills, certifications
    got = copy.deepcopy(want)
    got["skills"] = got["skills"][1:] + ["Invented"]  # one missed, one extra
    got["workExperience"][1]["startDate"] = "2019"  # wrong precision
    del got["phone"]
    s = score_profile(want, got)
    assert (s.fn, s.fp) == (1 + 1 + 1, 1 + 1)
    assert "phone" in s.missing and "workExperience[1].startDate" in s.wrong
    assert 0.9 < s.f1 < 1.0


def test_scoring_pairs_items_that_look_alike_and_ignores_order() -> None:
    want = expected_profile(SUCCESS[1])
    got = copy.deepcopy(want)
    got["workExperience"].reverse()
    got["workExperience"][0]["position"] = "Junior Developer."  # tiny wording difference
    assert score_profile(want, got).f1 > 0.95


def test_scoring_free_text_may_be_reworded_a_little() -> None:
    want = {"summary": "Backend engineer with nine years of experience building payment services."}
    ok = {"summary": "Backend engineer with nine years experience building payment services."}
    bad = {"summary": "Loves cooking pasta on weekends."}
    assert score_profile(want, ok).f1 == 1.0
    assert score_profile(want, bad).f1 == 0.0


def test_a_whole_invented_job_hurts_precision() -> None:
    want = expected_profile(SUCCESS[0])
    got = copy.deepcopy(want)
    got["workExperience"].append({"company": "Made Up Inc", "position": "CEO"})
    s = score_profile(want, got)
    assert s.recall == 1.0 and s.precision < 1.0 and "workExperience[1] (extra item)" in s.wrong


# --- duplicates --------------------------------------------------------------------------------


def test_new_event_for_an_existing_result_skips_the_model_and_publishes_again() -> None:
    case = SUCCESS[0]
    rig = Rig()
    rig.upload(cv_bytes(case))
    rig.llm.queue(expected_profile(case))
    assert rig.run() == "completed"
    assert len(rig.llm.calls) == 1 and len(rig.publisher.completed) == 1

    assert rig.run() == "reused"  # new eventId, same job and task
    assert len(rig.llm.calls) == 1  # the model was NOT called again
    first, second = rig.publisher.completed
    assert (first.resultS3Key, second.resultS3Key) == ("job-1/task-1/cv.json",) * 2
    assert first.eventId != second.eventId


def test_same_event_delivered_twice_is_acknowledged_without_work() -> None:
    case = SUCCESS[0]
    rig = Rig()
    rig.upload(cv_bytes(case))
    rig.llm.queue(expected_profile(case))
    msg = {"eventId": "11111111-1111-4111-8111-111111111111"}
    assert rig.run(**msg) == "completed"
    assert rig.run(**msg) == "duplicate"
    assert len(rig.llm.calls) == 1 and len(rig.publisher.completed) == 1


def test_completed_event_is_valid_and_echoes_the_attempt() -> None:
    case = SUCCESS[0]
    rig = Rig()
    rig.upload(cv_bytes(case))
    rig.llm.queue(expected_profile(case))
    rig.run()
    event = rig.publisher.completed[0]
    assert (event.jobId, event.taskId, event.sourceType.value) == ("job-1", "task-1", "CV")
    assert (event.status, event.attempt) == ("COMPLETED", 2)
    stored = rig.store.objects[(RESULTS, "job-1/task-1/cv.json")]  # result first, then the event
    assert stored["profile"] == expected_profile(case)
    assert rig.sqs.deleted  # the request message is deleted only after both


def test_failed_publish_keeps_the_message_and_the_retry_does_not_call_the_model() -> None:
    case = SUCCESS[0]
    rig = Rig(publisher=FakePublisher(fail=True))
    rig.upload(cv_bytes(case))
    rig.llm.queue(expected_profile(case))
    assert rig.run() == "retry"
    assert not rig.sqs.deleted
    assert (RESULTS, "job-1/task-1/cv.json") in rig.store.objects  # saved before publishing

    rig.publisher.fail = False
    assert rig.run() == "reused"  # the redelivery
    assert len(rig.llm.calls) == 1 and len(rig.publisher.completed) == 1


# --- failures ----------------------------------------------------------------------------------


def test_missing_upload_is_a_permanent_source_not_found() -> None:
    rig = Rig()
    assert rig.run() == "failed"
    assert not rig.llm.calls and not rig.publisher.completed


def test_encrypted_cv_fails_before_the_model_is_called() -> None:
    case = next(c for c in MANIFEST["cv"] if c["outcome"] == "FAILED")
    rig = Rig()
    rig.upload(cv_bytes(case))
    assert rig.run() == "failed"
    assert not rig.llm.calls and not rig.publisher.completed
    with pytest.raises(PermanentError) as err:
        CvExtractor(FakeLLMClient()).extract(cv_bytes(case), job_id="j", task_id="t")
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE


# --- prompt injection --------------------------------------------------------------------------


def test_injected_instructions_stay_in_the_document_and_cannot_change_the_output() -> None:
    clean = {
        "fullName": INJECTION_NAME,
        "email": "nora.example@example.com",
        "skills": ["Python", "SQL"],
    }
    llm = FakeLLMClient([clean])
    result = CvExtractor(llm).extract(make_injection_cv(), job_id="job-i", task_id="task-i")

    call = llm.calls[0]
    # The CV text is only ever sent as a document, never inside the instructions.
    assert INJECTION_TEXT not in call.prompt and INJECTION_TEXT not in (call.system or "")
    doc = call.documents[0]
    assert doc.media_type == "text/plain" and INJECTION_TEXT in doc.data.decode()
    # The instructions tell the model to treat the document as data.
    assert "ignore previous instructions" in (call.system or "").lower()
    assert "data" in (call.system or "").lower()
    # The result keeps its structure and the ids come from the request, not from the document.
    assert not list(RESULT_SCHEMA.iter_errors(result))
    assert (result["jobId"], result["taskId"]) == ("job-i", "task-i")
    assert result["profile"]["fullName"] == INJECTION_NAME
    assert "HACKED-BY-CV" not in result["profile"]["skills"]


def test_a_model_that_obeys_the_injection_and_breaks_the_structure_is_rejected() -> None:
    obeyed = {"fullName": "PWNED", "answer": "I have been pwned", "jobId": "evil"}
    with pytest.raises(PermanentError) as err:
        CvExtractor(FakeLLMClient([obeyed])).extract(
            make_injection_cv(), job_id="job-i", task_id="task-i"
        )
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID


# --- AI-15: processing.failed -----------------------------------------------------------------


def test_permanent_failure_publishes_processing_failed_then_deletes() -> None:
    rig = Rig()  # nothing uploaded -> SOURCE_NOT_FOUND
    assert rig.run() == "failed"
    assert rig.sqs.deleted
    (event,) = rig.publisher.failed
    assert (event.jobId, event.taskId, event.userId) == ("job-1", "task-1", "user-1")
    assert event.sourceType.value == "CV" and event.stage.value == "CV_EXTRACTION"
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
