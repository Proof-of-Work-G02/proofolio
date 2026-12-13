"""Job creation and relay recovery without external services."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

import pytest
from jsonschema import ValidationError as SchemaValidationError
from proofolio_contracts.models import (
    CvExtractRequested,
    GithubAnalyzeRequested,
    LinkedinExtractRequested,
)
from proofolio_outbox import OutboxRelay
from pydantic import BaseModel, ValidationError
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

from core_backend.db_models import CoreOutbox, Job, JobTask, User
from core_backend.ingestion import IngestedSources
from core_backend.main import _job_dispatched
from core_backend.orchestration import _event_validator, create_job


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

    tables = [
        cast(Table, model.__table__) for model in (User, Job, JobTask, CoreOutbox)
    ]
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


class FakeSqs:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict[str, Any]]] = []

    def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
        self.messages.append((QueueUrl, json.loads(MessageBody)))


@pytest.mark.parametrize(
    "github,linkedin,expected",
    [
        (None, None, ["CV"]),
        ("alex", None, ["CV", "GITHUB"]),
        (None, "u/j/linkedin-profile.pdf", ["CV", "LINKEDIN"]),
        ("alex", "u/j/linkedin-profile.pdf", ["CV", "GITHUB", "LINKEDIN"]),
    ],
)
def test_job_commit_then_relay(
    factory: sessionmaker[Session],
    github: str | None,
    linkedin: str | None,
    expected: list[str],
) -> None:
    user_id, job_id = uuid4(), uuid4()
    with factory.begin() as db:
        db.add(User(id=user_id, email="test@example.com", name="Test"))
    response = create_job(
        IngestedSources(user_id, job_id, "classic", "u/j/cv.pdf", github, linkedin),
        factory,
    )
    assert response.status == "QUEUED"
    assert [task.sourceType for task in response.tasks] == expected
    assert all(task.status == "PENDING" for task in response.tasks)
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "QUEUED"
        tasks = db.scalars(select(JobTask)).all()
        rows = db.scalars(select(CoreOutbox)).all()
        assert len(tasks) == len(rows) == len(expected)
        assert all(task.attempt == 1 for task in tasks)
        models: dict[str, type[BaseModel]] = {
            "CV": CvExtractRequested,
            "GITHUB": GithubAnalyzeRequested,
            "LINKEDIN": LinkedinExtractRequested,
        }
        for task, row in zip(tasks, rows):
            assert row.sent_at is None
            assert getattr(
                models[task.source_type].model_validate(row.payload), "taskId"
            ) == str(task.id)

    # Simulate process death after the transaction committed and before any publish.
    sqs = FakeSqs()
    urls = {
        "cv-extraction": "cv",
        "github-analysis": "github",
        "linkedin-extraction": "linkedin",
    }
    relay = OutboxRelay(factory, CoreOutbox, urls, sqs, _job_dispatched)
    while relay.run_once():
        pass
    assert len(sqs.messages) == len(expected)
    assert {body["event"] for _, body in sqs.messages} == {
        row.event_type for row in rows
    }
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "PROCESSING"
        assert all(row.sent_at is not None for row in db.scalars(select(CoreOutbox)))


def test_publish_twice_after_crash_before_mark(factory: sessionmaker[Session]) -> None:
    user_id, job_id = uuid4(), uuid4()
    with factory.begin() as db:
        db.add(User(id=user_id, email="test@example.com", name="Test"))
    create_job(
        IngestedSources(user_id, job_id, "classic", "u/j/cv.pdf", None, None), factory
    )
    sqs = FakeSqs()

    def crash(_db: Session, _row: CoreOutbox) -> None:
        raise RuntimeError("crash after SQS accepted message")

    crashed = OutboxRelay(factory, CoreOutbox, {"cv-extraction": "cv"}, sqs, crash)
    assert crashed.run_once()
    with factory() as db:
        job = db.get(Job, job_id)
        row = db.scalar(select(CoreOutbox))
        assert job is not None and job.status == "QUEUED"
        assert row is not None and row.sent_at is None
    recovered = OutboxRelay(
        factory, CoreOutbox, {"cv-extraction": "cv"}, sqs, _job_dispatched
    )
    assert recovered.run_once()
    assert len(sqs.messages) == 2
    assert sqs.messages[0] == sqs.messages[1]
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "PROCESSING"
        assert len(db.scalars(select(JobTask)).all()) == 1


@pytest.mark.parametrize("failure", ["unknown_queue", "sqs_rejected"])
def test_failed_row_does_not_block_later_events(
    factory: sessionmaker[Session], failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [100.0]
    monkeypatch.setattr("proofolio_outbox.monotonic", lambda: now[0])
    user_id, job_id = uuid4(), uuid4()
    with factory.begin() as db:
        db.add(User(id=user_id, email="test@example.com", name="Test"))
    create_job(
        IngestedSources(user_id, job_id, "classic", "u/j/cv.pdf", "alex", None),
        factory,
    )
    with factory.begin() as db:
        cv = db.scalar(select(CoreOutbox).where(CoreOutbox.queue == "cv-extraction"))
        assert cv is not None
        cv.created_at = datetime(2020, 1, 1, tzinfo=UTC)

    class RejectingSqs(FakeSqs):
        reject_cv = True

        def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
            if self.reject_cv and QueueUrl == "cv":
                raise ValueError("SQS rejected this message")
            super().send_message(QueueUrl=QueueUrl, MessageBody=MessageBody)

    sqs = RejectingSqs()
    urls = {"github-analysis": "github"}
    if failure == "sqs_rejected":
        urls["cv-extraction"] = "cv"
    relay = OutboxRelay(factory, CoreOutbox, urls, sqs, _job_dispatched)
    assert relay.run_once()  # CV fails and is skipped for this cycle.
    assert relay.run_once()  # GitHub can still publish.
    assert [queue for queue, _ in sqs.messages] == ["github"]
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "QUEUED"
    assert not relay.run_once()  # CV is cooling down.
    urls["cv-extraction"] = "cv"
    sqs.reject_cv = False
    now[0] += 6
    assert relay.run_once()
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "PROCESSING"


def test_invalid_payload_rolls_back_job_and_tasks(
    factory: sessionmaker[Session],
) -> None:
    user_id, job_id = uuid4(), uuid4()
    with factory.begin() as db:
        db.add(User(id=user_id, email="test@example.com", name="Test"))
    with pytest.raises(ValidationError):
        create_job(
            IngestedSources(user_id, job_id, "classic", "/invalid-key.pdf", None, None),
            factory,
        )
    with factory() as db:
        assert db.get(Job, job_id) is None
        assert db.scalars(select(JobTask)).all() == []
        assert db.scalars(select(CoreOutbox)).all() == []


def test_schema_requires_utc_z_suffix() -> None:
    payload = json.loads(
        (
            Path(__file__).resolve().parents[3]
            / "contracts/examples/cv.extract.requested.json"
        ).read_text(encoding="utf-8")
    )
    payload["occurredAt"] = "2026-11-17T14:30:00+00:00"
    with pytest.raises(SchemaValidationError):
        _event_validator("cv.extract.requested").validate(payload)
