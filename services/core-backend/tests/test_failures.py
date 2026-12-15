"""website.failed, the DLQ listener and the watchdog, no external services."""

import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from proofolio_contracts.models import ErrorCode
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from test_results import (
    USER_ID,
    Aggregations,
    FakeStore,
    aggregations,
    completed,
    factory,
    failed,
    handler,
    job_row,
    make_job,
    put_result,
    store,
    task_row,
)

from core_backend.aggregation import ProfileAggregator
from core_backend.config import Settings
from core_backend.db_models import CoreOutbox, DlqSeen, Job, Profile
from core_backend.dlq import DlqListener, DlqOutcome
from core_backend.failure_messages import GENERIC_MESSAGE, MESSAGES, user_message
from core_backend.results import LeaveForDlq, Outcome, ProcessingResultsHandler
from core_backend.watchdog import Watchdog

__all__ = ["aggregations", "factory", "handler", "store"]  # shared fixtures

SHORT = timedelta(seconds=1)
STATUSES = ("QUEUED", "PROCESSING", "AGGREGATING", "GENERATING", "PUBLISHING")


def make_website_job(
    factory: sessionmaker[Session], status: str, website_id: UUID | None = None
) -> tuple[UUID, UUID]:
    """A job past aggregation, with its profile."""
    job_id, _ = make_job(factory, status=status)
    profile_id = uuid4()
    with factory.begin() as db:
        db.add(Profile(id=profile_id, user_id=USER_ID, job_id=job_id, profile_data={}))
        db.execute(update(Job).where(Job.id == job_id).values(website_id=website_id))
    return job_id, profile_id


def event(name: str, job_id: UUID, **fields: Any) -> str:
    return json.dumps(
        {
            "schemaVersion": 1,
            "eventId": str(uuid4()),
            "event": name,
            "occurredAt": "2026-12-14T10:00:00Z",
            "jobId": str(job_id),
            "userId": str(USER_ID),
            **{key: str(v) if isinstance(v, UUID) else v for key, v in fields.items()},
        }
    )


def website_failed(job_id: UUID, profile_id: UUID, stage: str, **fields: Any) -> str:
    return event(
        "website.failed",
        job_id,
        **{
            "profileId": profile_id,
            "stage": stage,
            "errorCode": "AI_OUTPUT_INVALID",
            "errorMessage": "Traceback: internal detail from the producer",
            "retryable": True,
            "attempts": 3,
            **fields,
        },
    )


# -- website.failed -------------------------------------------------------------------


def test_generation_failure_fails_the_job_and_keeps_the_website(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    job_id, profile_id = make_website_job(factory, "GENERATING")
    website_id = uuid4()
    body = website_failed(
        job_id, profile_id, "WEBSITE_GENERATION", websiteId=str(website_id)
    )

    assert handler.handle(body) == Outcome.APPLIED
    assert handler.handle(body) == Outcome.IGNORED

    job = job_row(factory, job_id)
    assert (job.status, job.website_id) == ("FAILED", website_id)
    assert (job.failed_stage, job.error_code) == (
        "WEBSITE_GENERATION",
        "AI_OUTPUT_INVALID",
    )
    assert job.error_message == MESSAGES[ErrorCode.AI_OUTPUT_INVALID]
    assert job.failed_retryable is True
    assert job.failed_at is not None


def test_publish_failure_returns_the_job_to_preview_ready(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    website_id = uuid4()
    job_id, profile_id = make_website_job(factory, "PUBLISHING", website_id)
    body = website_failed(
        job_id,
        profile_id,
        "WEBSITE_PUBLISHING",
        websiteId=str(website_id),
        errorCode="PUBLISH_ASSET_ERROR",
    )

    assert handler.handle(body) == Outcome.APPLIED

    job = job_row(factory, job_id)
    assert (job.status, job.website_id) == ("PREVIEW_READY", website_id)
    assert job.failed_stage == "WEBSITE_PUBLISHING"
    assert job.error_message == MESSAGES[ErrorCode.PUBLISH_ASSET_ERROR]
    assert job.failed_at is None  # the job never entered FAILED


@pytest.mark.parametrize(
    ("status", "stage"),
    [
        ("PUBLISHING", "WEBSITE_GENERATION"),
        ("PREVIEW_READY", "WEBSITE_PUBLISHING"),
        ("FAILED", "WEBSITE_GENERATION"),
        ("PUBLISHED", "WEBSITE_PUBLISHING"),
    ],
)
def test_late_website_failure_changes_nothing(
    factory: sessionmaker[Session],
    handler: ProcessingResultsHandler,
    status: str,
    stage: str,
) -> None:
    job_id, profile_id = make_website_job(factory, status)

    body = website_failed(job_id, profile_id, stage)

    assert handler.handle(body) == Outcome.IGNORED
    assert job_row(factory, job_id).status == status


def test_website_failed_for_foreign_ids_goes_to_dlq(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    job_id, profile_id = make_website_job(factory, "PUBLISHING", uuid4())

    for body in (
        website_failed(uuid4(), profile_id, "WEBSITE_GENERATION"),
        website_failed(job_id, uuid4(), "WEBSITE_GENERATION"),
        website_failed(job_id, profile_id, "WEBSITE_GENERATION", userId="other"),
        website_failed(
            job_id, profile_id, "WEBSITE_PUBLISHING", websiteId=str(uuid4())
        ),
    ):
        with pytest.raises(LeaveForDlq):
            handler.handle(body)
    assert job_row(factory, job_id).status == "PUBLISHING"


def test_unknown_error_code_is_rejected_by_the_contract(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    job_id, profile_id = make_website_job(factory, "GENERATING")

    with pytest.raises(LeaveForDlq, match="schema"):
        handler.handle(
            website_failed(
                job_id, profile_id, "WEBSITE_GENERATION", errorCode="SOMETHING_NEW"
            )
        )


def test_successful_publish_clears_the_earlier_error(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    website_id = uuid4()
    job_id, profile_id = make_website_job(factory, "PUBLISHING", website_id)
    handler.handle(website_failed(job_id, profile_id, "WEBSITE_PUBLISHING"))
    with factory.begin() as db:
        db.execute(update(Job).where(Job.id == job_id).values(status="PUBLISHING"))

    handler.handle(
        event(
            "website.published",
            job_id,
            websiteId=website_id,
            slug="alex",
            status="PUBLISHED",
            url="https://alex.example.com",
        )
    )

    job = job_row(factory, job_id)
    assert job.status == "PUBLISHED"
    assert (job.failed_stage, job.error_code, job.error_message) == (None, None, None)


def test_every_failure_code_has_a_short_safe_message() -> None:
    for code in ErrorCode:
        assert 0 < len(user_message(code.value)) <= 500
    assert user_message("NOT_A_CODE") == GENERIC_MESSAGE
    assert user_message("BAD_REQUEST") == GENERIC_MESSAGE


# -- DLQ listener ---------------------------------------------------------------------


class FakeDlqSqs:
    """Holds messages forever, like a DLQ nobody deletes from."""

    def __init__(self) -> None:
        self.queues: dict[str, list[dict[str, str]]] = {}
        self.visible: set[str] = set()
        self.other_calls: list[str] = []

    def put(self, queue: str, body: str, message_id: str | None = None) -> None:
        message = {"MessageId": message_id or str(uuid4()), "Body": body}
        self.queues.setdefault(queue, []).append(message)

    def redeliver(self) -> None:
        self.visible.clear()

    def receive_message(self, *, QueueUrl: str, **_: Any) -> dict[str, Any]:
        if QueueUrl == "broken":
            raise RuntimeError("queue unreachable")
        messages = [
            m
            for m in self.queues.get(QueueUrl, [])
            if m["MessageId"] not in self.visible
        ][:10]
        self.visible.update(m["MessageId"] for m in messages)
        return {"Messages": messages}

    def __getattr__(self, name: str) -> Any:
        # delete_message, send_message, ... must never be used on a DLQ.
        self.other_calls.append(name)
        raise AssertionError(name)


@pytest.fixture
def sqs() -> FakeDlqSqs:
    return FakeDlqSqs()


@pytest.fixture
def listener(
    sqs: FakeDlqSqs, factory: sessionmaker[Session], aggregations: Aggregations
) -> DlqListener:
    names = (
        "cv-extraction",
        "github-analysis",
        "linkedin-extraction",
        "website-generation",
        "website-publishing",
        "processing-results",
    )
    queues = {f"{n}-dlq": f"{n}-dlq" for n in names}
    return DlqListener(sqs, queues, factory, aggregations)


def request(job_id: UUID, task_id: UUID, **fields: Any) -> str:
    return event("cv.extract.requested", job_id, taskId=task_id, attempt=1, **fields)


def seen(factory: sessionmaker[Session]) -> int:
    with factory() as db:
        return len(db.scalars(select(DlqSeen)).all())


def test_dead_cv_request_fails_the_job_once(
    factory: sessionmaker[Session], sqs: FakeDlqSqs, listener: DlqListener
) -> None:
    job_id, tasks = make_job(factory)
    body = request(job_id, tasks["CV"])
    sqs.put("cv-extraction-dlq", body, "m-1")

    listener.sweep()
    first = job_row(factory, job_id)
    sqs.redeliver()
    listener.sweep()

    assert (first.status, first.error_code) == ("FAILED", "RETRIES_EXHAUSTED")
    assert (first.failed_stage, first.failed_retryable) == ("CV_EXTRACTION", True)
    assert job_row(factory, job_id).failed_at == first.failed_at
    assert task_row(factory, tasks["CV"]).status == "FAILED"
    assert listener.handle("cv-extraction-dlq", "m-1", body) == DlqOutcome.SEEN
    assert seen(factory) == 1
    # Never deleted, re-sent or changed: the message stays for the operator.
    assert sqs.other_calls == []
    assert len(sqs.queues["cv-extraction-dlq"]) == 1


def test_dead_optional_request_warns_and_starts_aggregation(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    listener: DlqListener,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    key = put_result(store, job_id, tasks["CV"], "CV")
    handler.handle(completed(job_id, tasks["CV"], "CV", key))

    outcome = listener.handle(
        "github-analysis-dlq", "m-1", request(job_id, tasks["GITHUB"])
    )

    job = job_row(factory, job_id)
    assert outcome == DlqOutcome.APPLIED
    assert job.status == "AGGREGATING"
    assert [(w["sourceType"], w["errorCode"]) for w in job.warnings] == [
        ("GITHUB", "RETRIES_EXHAUSTED")
    ]
    assert aggregations.calls == [job_id]


@pytest.mark.parametrize(
    ("status", "dlq", "name", "expected", "stage"),
    [
        (
            "GENERATING",
            "website-generation-dlq",
            "profile.ready",
            "FAILED",
            "WEBSITE_GENERATION",
        ),
        (
            "PUBLISHING",
            "website-publishing-dlq",
            "website.publish.requested",
            "PREVIEW_READY",
            "WEBSITE_PUBLISHING",
        ),
        (
            "GENERATING",
            "processing-results-dlq",
            "website.generated",
            "FAILED",
            "WEBSITE_GENERATION",
        ),
    ],
)
def test_dead_website_message_marks_the_job(
    factory: sessionmaker[Session],
    listener: DlqListener,
    status: str,
    dlq: str,
    name: str,
    expected: str,
    stage: str,
) -> None:
    website_id = uuid4()
    job_id, profile_id = make_website_job(factory, status, website_id)
    body = event(name, job_id, profileId=profile_id, websiteId=website_id)

    assert listener.handle(dlq, "m-1", body) == DlqOutcome.APPLIED

    job = job_row(factory, job_id)
    assert (job.status, job.failed_stage) == (expected, stage)
    assert job.error_code == "RETRIES_EXHAUSTED"


def test_dead_results_for_tasks_and_website_failures_are_applied(
    factory: sessionmaker[Session], listener: DlqListener
) -> None:
    job_id, tasks = make_job(factory)
    other, profile_id = make_website_job(factory, "GENERATING")

    listener.handle(
        "processing-results-dlq",
        "m-1",
        completed(job_id, tasks["CV"], "CV", "some/key.json"),
    )
    # An error code the contract does not know: rejected by the consumer, but the
    # job still ends with a safe message.
    listener.handle(
        "processing-results-dlq",
        "m-2",
        website_failed(
            other, profile_id, "WEBSITE_GENERATION", errorCode="SOMETHING_NEW"
        ),
    )

    for failed_job in (job_row(factory, job_id), job_row(factory, other)):
        assert (failed_job.status, failed_job.error_code) == (
            "FAILED",
            "RETRIES_EXHAUSTED",
        )


@pytest.mark.parametrize(
    "body",
    ["not json", "[]", "{}", '{"jobId": "job-456"}', '{"jobId": 7}', "[" * 100_000],
)
def test_poison_message_without_ids_only_alarms(
    factory: sessionmaker[Session],
    sqs: FakeDlqSqs,
    listener: DlqListener,
    body: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    job_id, tasks = make_job(factory)
    sqs.put("cv-extraction-dlq", body)

    with caplog.at_level(logging.ERROR, logger="core_backend.dlq"):
        listener.sweep()
        sqs.redeliver()
        listener.sweep()

    assert [getattr(r, "event", None) for r in caplog.records] == ["dlq.poison"]
    assert job_row(factory, job_id).status == "PROCESSING"
    assert task_row(factory, tasks["CV"]).status == "PENDING"
    assert sqs.other_calls == []


def test_ids_that_do_not_belong_together_are_poison(
    factory: sessionmaker[Session], listener: DlqListener
) -> None:
    job_id, tasks = make_job(factory)
    _, other_tasks = make_job(factory)
    website_job, _ = make_website_job(factory, "GENERATING")

    bodies = [
        ("cv-extraction-dlq", request(job_id, other_tasks["CV"])),
        ("cv-extraction-dlq", request(job_id, tasks["CV"], userId="someone-else")),
        ("github-analysis-dlq", request(job_id, tasks["CV"])),
        ("website-generation-dlq", event("profile.ready", website_job)),
        (
            "website-generation-dlq",
            event("profile.ready", website_job, profileId=uuid4()),
        ),
    ]
    for index, (dlq, body) in enumerate(bodies):
        assert listener.handle(dlq, f"m-{index}", body) == DlqOutcome.POISON

    assert job_row(factory, job_id).status == "PROCESSING"
    assert job_row(factory, website_job).status == "GENERATING"


def test_dead_message_from_an_older_attempt_is_ignored(
    factory: sessionmaker[Session], listener: DlqListener
) -> None:
    job_id, tasks = make_job(factory)

    body = event("cv.extract.requested", job_id, taskId=tasks["CV"], attempt=2)

    assert listener.handle("cv-extraction-dlq", "m-1", body) == DlqOutcome.IGNORED
    assert job_row(factory, job_id).status == "PROCESSING"


def test_sweep_reads_every_batch_and_survives_a_broken_queue(
    factory: sessionmaker[Session], sqs: FakeDlqSqs, aggregations: Aggregations
) -> None:
    listener = DlqListener(
        sqs,
        {"cv-extraction-dlq": "broken", "github-analysis-dlq": "ok"},
        factory,
        aggregations,
    )
    for _ in range(25):
        sqs.put("ok", "not json")

    listener.sweep()

    assert seen(factory) == 25


# -- watchdog ------------------------------------------------------------------------


def watchdog(
    factory: sessionmaker[Session], aggregate: Any, *statuses: str
) -> Watchdog:
    return Watchdog(factory, aggregate, {s: SHORT for s in statuses or STATUSES})


def age(factory: sessionmaker[Session], job_id: UUID, seconds: float = 60) -> None:
    with factory.begin() as db:
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(status_changed_at=datetime.now(UTC) - timedelta(seconds=seconds))
        )


@pytest.mark.parametrize(
    ("status", "expected", "stage"),
    [
        ("QUEUED", "FAILED", "CV_EXTRACTION"),
        ("PROCESSING", "FAILED", "CV_EXTRACTION"),
        ("AGGREGATING", "FAILED", "WEBSITE_GENERATION"),
        ("GENERATING", "FAILED", "WEBSITE_GENERATION"),
        ("PUBLISHING", "PREVIEW_READY", "WEBSITE_PUBLISHING"),
    ],
)
def test_watchdog_times_out_only_stuck_jobs(
    factory: sessionmaker[Session],
    aggregations: Aggregations,
    status: str,
    expected: str,
    stage: str,
) -> None:
    stuck, _ = make_job(factory, status=status)
    fresh, _ = make_job(factory, status=status)
    age(factory, stuck)
    age(factory, fresh, seconds=0)
    dog = watchdog(factory, aggregations)

    dog.sweep()
    dog.sweep()

    job = job_row(factory, stuck)
    assert (job.status, job.failed_stage, job.error_code) == (
        expected,
        stage,
        "TIMEOUT",
    )
    assert job.error_message == MESSAGES[ErrorCode.TIMEOUT]
    assert job.failed_retryable is True
    assert job_row(factory, fresh).status == status
    assert aggregations.calls == ([stuck] if status == "AGGREGATING" else [])


@pytest.mark.parametrize("status", ["PREVIEW_READY", "PUBLISHED", "FAILED"])
def test_watchdog_leaves_resting_jobs_alone(
    factory: sessionmaker[Session], aggregations: Aggregations, status: str
) -> None:
    job_id, _ = make_job(factory, status=status)
    age(factory, job_id, seconds=10**7)

    watchdog(factory, aggregations).sweep()

    assert job_row(factory, job_id).status == status


def test_watchdog_timed_out_optional_task_only_warns(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    key = put_result(store, job_id, tasks["CV"], "CV")
    handler.handle(completed(job_id, tasks["CV"], "CV", key))
    age(factory, job_id)

    watchdog(factory, aggregations).sweep()

    job = job_row(factory, job_id)
    assert (job.status, job.error_code) == ("AGGREGATING", None)
    assert [(w["sourceType"], w["errorCode"]) for w in job.warnings] == [
        ("GITHUB", "TIMEOUT")
    ]
    assert task_row(factory, tasks["GITHUB"]).error_code == "TIMEOUT"
    assert aggregations.calls == [job_id]


def test_watchdog_timed_out_cv_fails_the_job_and_all_pending_tasks(
    factory: sessionmaker[Session], aggregations: Aggregations
) -> None:
    job_id, tasks = make_job(factory, ("GITHUB", "CV", "LINKEDIN"))
    age(factory, job_id)

    watchdog(factory, aggregations).sweep()

    job = job_row(factory, job_id)
    assert (job.status, job.error_code, job.warnings) == ("FAILED", "TIMEOUT", [])
    assert {task_row(factory, t).status for t in tasks.values()} == {"FAILED"}
    assert aggregations.calls == []


def test_watchdog_keeps_the_error_of_a_failed_cv(
    factory: sessionmaker[Session],
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    handler.handle(failed(job_id, tasks["CV"], "CV", "SOURCE_UNREADABLE"))
    age(factory, job_id)

    watchdog(factory, aggregations).sweep()

    assert job_row(factory, job_id).error_code == "SOURCE_UNREADABLE"
    assert task_row(factory, tasks["GITHUB"]).status == "PENDING"


@pytest.mark.parametrize("readable", [True, False])
def test_watchdog_redrives_stuck_aggregation_once(
    factory: sessionmaker[Session], store: FakeStore, readable: bool
) -> None:
    job_id, tasks = make_job(factory)
    key = put_result(store, job_id, tasks["CV"], "CV")
    # The first aggregation is lost, as after a crash.
    ProcessingResultsHandler(factory, store, lambda _: None).handle(
        completed(job_id, tasks["CV"], "CV", key)
    )
    age(factory, job_id)
    if not readable:
        store.objects.clear()

    watchdog(factory, ProfileAggregator(factory, store)).sweep()

    job = job_row(factory, job_id)
    with factory() as db:
        queued = db.scalars(select(CoreOutbox)).all()
    if readable:
        assert (job.status, job.error_code) == ("GENERATING", None)
        assert [row.event_type for row in queued] == ["profile.ready"]
    else:
        assert (job.status, job.error_code) == ("FAILED", "TIMEOUT")
        assert queued == []


def test_documented_thresholds_are_the_defaults() -> None:
    defaults = {
        name.removeprefix("watchdog_").removesuffix("_timeout_seconds"): f.default
        for name, f in Settings.model_fields.items()
        if name.endswith("_timeout_seconds")
    }
    assert defaults == {
        "queued": 300,
        "processing": 1800,
        "aggregating": 300,
        "generating": 1800,
        "publishing": 600,
    }
