"""processing.completed and processing.failed handling (BE-14), no external services."""

import json
from collections.abc import Iterator
from datetime import UTC
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from sqlalchemy import (
    CheckConstraint,
    Column,
    DefaultClause,
    Table,
    create_engine,
    event,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import ExtractionResult, Job, JobTask
from core_backend.results import (
    LeaveForDlq,
    Outcome,
    ProcessingResultsHandler,
    ResultsConsumer,
)

EXAMPLES = Path(__file__).resolve().parents[3] / "contracts" / "examples"


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "JSON"


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("ATTACH DATABASE ':memory:' AS core")
        dbapi_connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        dbapi_connection.create_function(
            "jsonb_typeof",
            1,
            lambda value: "array" if isinstance(json.loads(value), list) else "object",
        )

    tables = [cast(Table, m.__table__) for m in (Job, JobTask, ExtractionResult)]
    warnings = cast(Column[Any], Job.__table__.c.warnings)
    checks = [
        (table, constraint)
        for table in tables
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    ]
    original_default = warnings.server_default
    try:
        for table, constraint in checks:
            table.constraints.remove(constraint)
        warnings.server_default = DefaultClause(text("'[]'"))
        for table in tables:
            table.create(engine)
        yield sessionmaker(engine, expire_on_commit=False)
    finally:
        for table, constraint in checks:
            table.constraints.add(constraint)
        warnings.server_default = original_default
        engine.dispose()


class FakeStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.reads = 0

    def read(self, key: str) -> bytes:
        self.reads += 1
        return self.objects[key]


class Aggregations:
    def __init__(self) -> None:
        self.calls: list[UUID] = []

    def __call__(self, job_id: UUID) -> None:
        self.calls.append(job_id)


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def aggregations() -> Aggregations:
    return Aggregations()


@pytest.fixture
def handler(
    factory: sessionmaker[Session], store: FakeStore, aggregations: Aggregations
) -> ProcessingResultsHandler:
    return ProcessingResultsHandler(factory, store, aggregations)


USER_ID = uuid4()


def make_job(
    factory: sessionmaker[Session],
    sources: tuple[str, ...] = ("CV",),
    status: str = "PROCESSING",
) -> tuple[UUID, dict[str, UUID]]:
    job_id = uuid4()
    task_ids = {source: uuid4() for source in sources}
    with factory.begin() as db:
        db.add(Job(id=job_id, user_id=USER_ID, template_id="classic", status=status))
        for source, task_id in task_ids.items():
            db.add(
                JobTask(
                    id=task_id,
                    job_id=job_id,
                    source_type=source,
                    status="PENDING",
                    attempt=1,
                )
            )
    return job_id, task_ids


RESULT_EXAMPLES = {
    "CV": "cv-result",
    "GITHUB": "github-result",
    "LINKEDIN": "linkedin-result",
}


def put_result(store: FakeStore, job_id: UUID, task_id: UUID, source: str) -> str:
    data = json.loads((EXAMPLES / f"{RESULT_EXAMPLES[source]}.json").read_text("utf-8"))
    data["jobId"], data["taskId"] = str(job_id), str(task_id)
    key = f"{job_id}/{task_id}/{source.lower()}.json"
    store.objects[key] = json.dumps(data).encode()
    return key


def completed(job_id: UUID, task_id: UUID, source: str, key: str, **extra: Any) -> str:
    return json.dumps(
        {
            "schemaVersion": 1,
            "eventId": str(uuid4()),
            "event": "processing.completed",
            "occurredAt": "2026-12-14T10:00:00Z",
            "jobId": str(job_id),
            "taskId": str(task_id),
            "sourceType": source,
            "status": "COMPLETED",
            "resultS3Key": key,
            **extra,
        }
    )


STAGES = {
    "CV": "CV_EXTRACTION",
    "GITHUB": "GITHUB_ANALYSIS",
    "LINKEDIN": "LINKEDIN_EXTRACTION",
}


def failed(job_id: UUID, task_id: UUID, source: str, code: str, **extra: Any) -> str:
    return json.dumps(
        {
            "schemaVersion": 1,
            "eventId": str(uuid4()),
            "event": "processing.failed",
            "occurredAt": "2026-12-14T10:00:00Z",
            "jobId": str(job_id),
            "taskId": str(task_id),
            "userId": str(USER_ID),
            "sourceType": source,
            "stage": STAGES[source],
            "errorCode": code,
            "errorMessage": "The source could not be processed.",
            "retryable": False,
            "attempts": 1,
            **extra,
        }
    )


def job_row(factory: sessionmaker[Session], job_id: UUID) -> Job:
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None
        return job


def task_row(factory: sessionmaker[Session], task_id: UUID) -> JobTask:
    with factory() as db:
        task = db.get(JobTask, task_id)
        assert task is not None
        return task


def result_count(factory: sessionmaker[Session]) -> int:
    with factory() as db:
        return len(db.scalars(select(ExtractionResult)).all())


# -- processing.completed -------------------------------------------------------------


def test_completed_cv_records_result_and_starts_aggregation(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory)
    key = put_result(store, job_id, tasks["CV"], "CV")

    assert handler.handle(completed(job_id, tasks["CV"], "CV", key)) is Outcome.APPLIED

    task = task_row(factory, tasks["CV"])
    assert task.status == "COMPLETED" and task.completed_at is not None
    with factory() as db:
        result = db.scalars(select(ExtractionResult)).one()
    assert result.job_task_id == tasks["CV"]
    assert result.result_s3_key == key
    assert result.result_data is not None and result.result_data["taskId"] == str(
        tasks["CV"]
    )
    assert job_row(factory, job_id).status == "AGGREGATING"
    assert aggregations.calls == [job_id]


def test_duplicate_delivery_changes_nothing(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory)
    key = put_result(store, job_id, tasks["CV"], "CV")
    body = completed(job_id, tasks["CV"], "CV", key)

    assert handler.handle(body) is Outcome.APPLIED
    changed_at = job_row(factory, job_id).status_changed_at
    reads = store.reads
    assert handler.handle(body) is Outcome.IGNORED
    # A redelivery with a new eventId is still a duplicate by taskId.
    assert handler.handle(completed(job_id, tasks["CV"], "CV", key)) is Outcome.IGNORED

    assert store.reads == reads  # duplicates never read S3
    assert result_count(factory) == 1
    assert aggregations.calls == [job_id]
    assert job_row(factory, job_id).status_changed_at == changed_at


def test_event_for_failed_job_is_ignored(
    factory: sessionmaker[Session], store: FakeStore, handler: ProcessingResultsHandler
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    cv_key = put_result(store, job_id, tasks["CV"], "CV")
    assert handler.handle(failed(job_id, tasks["CV"], "CV", "SOURCE_UNREADABLE"))

    gh_key = put_result(store, job_id, tasks["GITHUB"], "GITHUB")
    late = completed(job_id, tasks["GITHUB"], "GITHUB", gh_key)
    assert handler.handle(late) is Outcome.IGNORED
    assert (
        handler.handle(completed(job_id, tasks["CV"], "CV", cv_key)) is Outcome.IGNORED
    )

    assert task_row(factory, tasks["GITHUB"]).status == "PENDING"
    assert job_row(factory, job_id).status == "FAILED"
    assert result_count(factory) == 0


def test_stale_attempt_is_ignored(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory)
    with factory.begin() as db:
        task = db.get(JobTask, tasks["CV"])
        assert task is not None
        task.attempt = 2
    key = put_result(store, job_id, tasks["CV"], "CV")

    assert handler.handle(completed(job_id, tasks["CV"], "CV", key)) is Outcome.IGNORED
    assert handler.handle(completed(job_id, tasks["CV"], "CV", key, attempt=1)) is (
        Outcome.IGNORED
    )
    stale_failure = failed(job_id, tasks["CV"], "CV", "SOURCE_UNREADABLE", attempt=1)
    assert handler.handle(stale_failure) is Outcome.IGNORED
    assert task_row(factory, tasks["CV"]).status == "PENDING"
    assert job_row(factory, job_id).status == "PROCESSING"

    assert handler.handle(completed(job_id, tasks["CV"], "CV", key, attempt=2)) is (
        Outcome.APPLIED
    )
    assert job_row(factory, job_id).status == "AGGREGATING"
    assert aggregations.calls == [job_id]


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        json.dumps({"schemaVersion": 1, "sourceType": "CV"}).encode(),
    ],
    ids=["malformed-json", "fails-schema"],
)
def test_invalid_result_fails_task_with_ai_output_invalid(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
    content: bytes,
) -> None:
    job_id, tasks = make_job(factory)
    store.objects["bad.json"] = content

    assert (
        handler.handle(completed(job_id, tasks["CV"], "CV", "bad.json"))
        is Outcome.APPLIED
    )

    task = task_row(factory, tasks["CV"])
    assert (task.status, task.error_code) == ("FAILED", "AI_OUTPUT_INVALID")
    assert task.error_message and task.failed_at is not None
    job = job_row(factory, job_id)
    assert (job.status, job.error_code, job.failed_stage) == (
        "FAILED",
        "AI_OUTPUT_INVALID",
        "CV_EXTRACTION",
    )
    assert job.failed_retryable is True
    assert result_count(factory) == 0
    assert aggregations.calls == []


def test_result_for_another_task_is_invalid(
    factory: sessionmaker[Session], store: FakeStore, handler: ProcessingResultsHandler
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    key = put_result(store, job_id, uuid4(), "GITHUB")

    handler.handle(completed(job_id, tasks["GITHUB"], "GITHUB", key))

    assert task_row(factory, tasks["GITHUB"]).error_code == "AI_OUTPUT_INVALID"
    warnings = job_row(factory, job_id).warnings
    assert [w["errorCode"] for w in warnings] == ["AI_OUTPUT_INVALID"]


def test_job_aggregates_only_when_last_task_is_terminal(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB", "LINKEDIN"))
    for source in ("LINKEDIN", "CV"):
        key = put_result(store, job_id, tasks[source], source)
        handler.handle(completed(job_id, tasks[source], source, key))
        assert job_row(factory, job_id).status == "PROCESSING"
    assert aggregations.calls == []

    key = put_result(store, job_id, tasks["GITHUB"], "GITHUB")
    handler.handle(completed(job_id, tasks["GITHUB"], "GITHUB", key))

    assert job_row(factory, job_id).status == "AGGREGATING"
    assert aggregations.calls == [job_id]
    assert result_count(factory) == 3


def test_queued_job_can_move_to_aggregating(
    factory: sessionmaker[Session], store: FakeStore, handler: ProcessingResultsHandler
) -> None:
    # The relay may not have marked the job PROCESSING yet when a result arrives.
    job_id, tasks = make_job(factory, status="QUEUED")
    key = put_result(store, job_id, tasks["CV"], "CV")
    handler.handle(completed(job_id, tasks["CV"], "CV", key))
    assert job_row(factory, job_id).status == "AGGREGATING"


def test_aggregation_error_does_not_undo_the_result(
    factory: sessionmaker[Session], store: FakeStore
) -> None:
    def broken(_job_id: UUID) -> None:
        raise RuntimeError("boom")

    handler = ProcessingResultsHandler(factory, store, broken)
    job_id, tasks = make_job(factory)
    key = put_result(store, job_id, tasks["CV"], "CV")

    assert handler.handle(completed(job_id, tasks["CV"], "CV", key)) is Outcome.APPLIED
    assert job_row(factory, job_id).status == "AGGREGATING"


# -- processing.failed ----------------------------------------------------------------


def test_github_failure_still_aggregates_with_one_warning(
    factory: sessionmaker[Session],
    store: FakeStore,
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    gh_failure = failed(job_id, tasks["GITHUB"], "GITHUB", "SOURCE_NOT_FOUND")
    assert handler.handle(gh_failure) is Outcome.APPLIED
    assert handler.handle(gh_failure) is Outcome.IGNORED  # duplicate adds no warning
    assert job_row(factory, job_id).status == "PROCESSING"

    key = put_result(store, job_id, tasks["CV"], "CV")
    handler.handle(completed(job_id, tasks["CV"], "CV", key))

    job = job_row(factory, job_id)
    assert job.status == "AGGREGATING"
    assert job.warnings == [
        {
            "sourceType": "GITHUB",
            "errorCode": "SOURCE_NOT_FOUND",
            "message": "The source could not be processed.",
        }
    ]
    task = task_row(factory, tasks["GITHUB"])
    assert (task.status, task.error_code) == ("FAILED", "SOURCE_NOT_FOUND")
    assert aggregations.calls == [job_id]


def test_failed_cv_fails_the_job(
    factory: sessionmaker[Session],
    handler: ProcessingResultsHandler,
    aggregations: Aggregations,
) -> None:
    job_id, tasks = make_job(factory, ("CV", "LINKEDIN"))
    before = job_row(factory, job_id).status_changed_at

    body = failed(job_id, tasks["CV"], "CV", "SOURCE_UNREADABLE", retryable=False)
    assert handler.handle(body) is Outcome.APPLIED

    job = job_row(factory, job_id)
    assert job.status == "FAILED"
    assert (
        job.failed_stage,
        job.error_code,
        job.error_message,
        job.failed_retryable,
    ) == (
        "CV_EXTRACTION",
        "SOURCE_UNREADABLE",
        "The source could not be processed.",
        False,
    )
    assert job.failed_at is not None
    assert job.status_changed_at.replace(tzinfo=UTC) >= before.replace(tzinfo=UTC)
    assert job.warnings == []
    assert task_row(factory, tasks["CV"]).status == "FAILED"
    assert aggregations.calls == []


def test_failure_for_completed_task_is_ignored(
    factory: sessionmaker[Session], store: FakeStore, handler: ProcessingResultsHandler
) -> None:
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    key = put_result(store, job_id, tasks["GITHUB"], "GITHUB")
    handler.handle(completed(job_id, tasks["GITHUB"], "GITHUB", key))

    late = failed(job_id, tasks["GITHUB"], "GITHUB", "SOURCE_NOT_FOUND")
    assert handler.handle(late) is Outcome.IGNORED
    assert task_row(factory, tasks["GITHUB"]).status == "COMPLETED"
    assert job_row(factory, job_id).warnings == []


# -- messages that go to the DLQ ------------------------------------------------------


def test_unknown_job_goes_to_dlq(
    factory: sessionmaker[Session], store: FakeStore, handler: ProcessingResultsHandler
) -> None:
    _job_id, tasks = make_job(factory)
    with pytest.raises(LeaveForDlq):
        handler.handle(completed(uuid4(), tasks["CV"], "CV", "x.json"))
    with pytest.raises(LeaveForDlq):
        handler.handle(failed(uuid4(), uuid4(), "CV", "SOURCE_UNREADABLE"))
    with pytest.raises(LeaveForDlq):
        handler.handle(completed("job-456", "task-789", "CV", "x.json"))  # type: ignore[arg-type]
    assert store.reads == 0


def test_task_of_another_job_goes_to_dlq(
    factory: sessionmaker[Session], handler: ProcessingResultsHandler
) -> None:
    job_a, _ = make_job(factory)
    _, tasks_b = make_job(factory, ("CV", "GITHUB"))
    with pytest.raises(LeaveForDlq):
        handler.handle(completed(job_a, tasks_b["CV"], "CV", "x.json"))
    with pytest.raises(LeaveForDlq):  # wrong source type for the task
        handler.handle(failed(job_a, tasks_b["GITHUB"], "CV", "SOURCE_UNREADABLE"))


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        "[]",
        json.dumps({"schemaVersion": 1, "event": "processing.completed"}),
        json.dumps({"schemaVersion": 2, "event": "processing.failed"}),
        json.dumps({"schemaVersion": 1, "event": "website.generated", "jobId": "j"}),
    ],
)
def test_invalid_messages_go_to_dlq(
    handler: ProcessingResultsHandler, body: str
) -> None:
    with pytest.raises(LeaveForDlq):
        handler.handle(body)


# -- consumer loop --------------------------------------------------------------------


class FakeSqs:
    def __init__(self, messages: list[dict[str, Any]]) -> None:
        self.messages = messages
        self.deleted: list[str] = []

    def receive_message(self, **_kwargs: Any) -> dict[str, Any]:
        messages, self.messages = self.messages, []
        return {"Messages": messages}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        self.deleted.append(ReceiptHandle)


def test_consumer_deletes_only_handled_messages(
    factory: sessionmaker[Session], store: FakeStore
) -> None:
    handler = ProcessingResultsHandler(factory, store, lambda _job: None)
    job_id, tasks = make_job(factory, ("CV", "GITHUB"))
    key = put_result(store, job_id, tasks["CV"], "CV")
    sqs = FakeSqs(
        [
            {"ReceiptHandle": "ok", "Body": completed(job_id, tasks["CV"], "CV", key)},
            {"ReceiptHandle": "dup", "Body": completed(job_id, tasks["CV"], "CV", key)},
            {
                "ReceiptHandle": "unknown",
                "Body": completed(uuid4(), uuid4(), "CV", key),
            },
            # S3 object missing: transient, left for redelivery.
            {
                "ReceiptHandle": "missing",
                "Body": completed(job_id, tasks["GITHUB"], "GITHUB", "nope.json"),
            },
            {"ReceiptHandle": "poison", "Body": "{"},
        ]
    )
    consumer = ResultsConsumer(sqs, "http://queue", handler)

    assert consumer.poll_once() == 5
    assert sqs.deleted == ["ok", "dup"]
    assert task_row(factory, tasks["GITHUB"]).status == "PENDING"
