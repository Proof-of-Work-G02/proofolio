"""GET /api/jobs/{jobId} against SQLite."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from sqlalchemy import CheckConstraint, Column, DefaultClause, Table, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from test_auth import auth_app as auth_app

from core_backend.auth import session_hash
from core_backend.db_models import Job, JobTask, Profile, SessionRecord, User
from core_backend.preview import website_reference
from core_backend.results import ProcessingResultsHandler

SCHEMAS = Path(__file__).resolve().parents[3] / "contracts" / "schemas"


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "JSON"


def assert_contract(body: object) -> None:
    registry: Registry[Any] = Registry()
    for path in SCHEMAS.rglob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    target = SCHEMAS / "http" / "job-status-response.schema.json"
    Draft202012Validator(
        json.loads(target.read_text(encoding="utf-8")), registry=registry
    ).validate(body)


@pytest.fixture
def job_tables(auth_app: FastAPI) -> Iterator[None]:
    """Create the job tables without their PostgreSQL-only DDL."""
    engine = auth_app.state.session_factory.kw["bind"]
    tables = [cast(Table, model.__table__) for model in (Job, JobTask)]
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
        with engine.begin() as db:
            db.exec_driver_sql("ATTACH DATABASE ':memory:' AS website")
            website_reference.create(db)
        yield
    finally:
        for table, constraint in checks:
            table.constraints.add(constraint)
        warnings.server_default = original_default


def sign_in(app: FastAPI, name: str) -> tuple[TestClient, UUID]:
    with app.state.session_factory() as db:
        user = User(id=uuid4(), email=f"{name}@example.com", name=name)
        db.add(user)
        db.flush()
        db.add(
            SessionRecord(
                id=session_hash(name),
                user_id=user.id,
                csrf_token="csrf",
                expires_at=datetime.now(UTC) + timedelta(days=1),
            )
        )
        db.commit()
    client = TestClient(app, base_url="https://localhost")
    client.cookies.set("pf_session", name)
    return client, user.id


def add_website(app: FastAPI, website_id: UUID, user_id: UUID) -> None:
    """The Website Service's row, which Core only reads."""
    with app.state.session_factory.begin() as db:
        db.execute(
            website_reference.insert().values(
                id=website_id, profile_id=uuid4(), user_id=user_id
            )
        )


def add_job(app: FastAPI, user_id: UUID, **values: Any) -> str:
    with app.state.session_factory.begin() as db:
        job = Job(
            id=uuid4(),
            user_id=user_id,
            template_id="classic",
            **{"status": "PROCESSING", **values},
        )
        db.add(job)
        db.flush()
        for source in ("GITHUB", "CV"):
            db.add(
                JobTask(id=uuid4(), job_id=job.id, source_type=source, status="PENDING")
            )
    return str(job.id)


@pytest.fixture
def owner(auth_app: FastAPI, job_tables: None) -> tuple[TestClient, UUID]:
    return sign_in(auth_app, "owner")


def test_new_job_has_tasks_and_an_empty_warnings_array(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    client, user_id = owner
    job_id = add_job(auth_app, user_id, status="QUEUED")

    body = client.get(f"/api/jobs/{job_id}").json()

    assert_contract(body)
    assert set(body) == {"jobId", "status", "tasks", "warnings"}
    assert body["warnings"] == []
    assert [task["sourceType"] for task in body["tasks"]] == ["CV", "GITHUB"]


def test_other_users_job_returns_404(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    job_id = add_job(auth_app, owner[1])
    stranger, _ = sign_in(auth_app, "stranger")

    foreign, unknown, malformed = (
        stranger.get(f"/api/jobs/{value}") for value in (job_id, uuid4(), "not-a-uuid")
    )

    for response in (foreign, unknown, malformed):
        assert response.status_code == 404
        error = response.json()["error"]
        assert (error["code"], error["message"]) == ("NOT_FOUND", "Not Found")


def test_signed_out_request_is_rejected(auth_app: FastAPI) -> None:
    client = TestClient(auth_app, base_url="https://localhost")

    response = client.get(f"/api/jobs/{uuid4()}")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_retry_requires_a_session(auth_app: FastAPI) -> None:
    response = TestClient(auth_app).post(f"/api/jobs/{uuid4()}/retry")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.parametrize("headers", [{}, {"X-CSRF-Token": "invalid"}])
def test_retry_requires_csrf(
    owner: tuple[TestClient, UUID], headers: dict[str, str]
) -> None:
    client, _ = owner
    response = client.post(f"/api/jobs/{uuid4()}/retry", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_INVALID"


def test_retry_hides_foreign_and_unknown_jobs(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    job_id = add_job(auth_app, owner[1])
    stranger, _ = sign_in(auth_app, "stranger")
    for wanted in (job_id, str(uuid4()), "invalid"):
        response = stranger.post(
            f"/api/jobs/{wanted}/retry", headers={"X-CSRF-Token": "csrf"}
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    ("status", "stage", "retryable"),
    [
        ("PROCESSING", None, None),
        ("FAILED", "CV_EXTRACTION", False),
        ("FAILED", "WEBSITE_PUBLISHING", True),
    ],
)
def test_ineligible_job_retries_return_conflict(
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    status: str,
    stage: str | None,
    retryable: bool | None,
) -> None:
    client, user = owner
    job_id = add_job(
        auth_app, user, status=status, failed_stage=stage, failed_retryable=retryable
    )
    response = client.post(
        f"/api/jobs/{job_id}/retry", headers={"X-CSRF-Token": "csrf"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "JOB_NOT_RETRYABLE"


def test_website_id_is_present_only_after_the_website_exists(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    client, user_id = owner
    job_id = add_job(auth_app, user_id, status="GENERATING")
    assert "websiteId" not in client.get(f"/api/jobs/{job_id}").json()

    website_id = uuid4()
    add_website(auth_app, website_id, user_id)
    with auth_app.state.session_factory.begin() as db:
        job = db.get(Job, UUID(job_id))
        job.status, job.website_id = "PREVIEW_READY", website_id

    body = client.get(f"/api/jobs/{job_id}").json()
    assert_contract(body)
    assert body["websiteId"] == str(website_id)
    assert "slug" not in body and "url" not in body


def test_failed_job_has_stage_and_retryable_and_keeps_warnings(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    client, user_id = owner
    warning = {
        "sourceType": "GITHUB",
        "errorCode": "SOURCE_NOT_FOUND",
        "message": "GitHub could not be imported.",
    }
    job_id = add_job(
        auth_app,
        user_id,
        status="FAILED",
        error_code="SOURCE_UNREADABLE",
        error_message="Your CV could not be read.",
        failed_stage="CV_EXTRACTION",
        failed_retryable=False,
        warnings=[warning],
    )

    body = client.get(f"/api/jobs/{job_id}").json()

    assert_contract(body)
    assert body["warnings"] == [warning]
    assert body["error"] == {
        "code": "SOURCE_UNREADABLE",
        "message": "Your CV could not be read.",
        "stage": "CV_EXTRACTION",
        "retryable": False,
    }


def test_published_job_has_slug_and_url(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    client, user_id = owner
    published = {
        "website_id": uuid4(),
        "slug": "alex-popescu",
        "published_url": "https://alex-popescu.ourdomain.com",
    }
    add_website(auth_app, cast(UUID, published["website_id"]), user_id)
    job_id = add_job(auth_app, user_id, status="PUBLISHED", **published)

    body = client.get(f"/api/jobs/{job_id}").json()

    assert_contract(body)
    assert body["slug"] == "alex-popescu"
    assert body["url"] == "https://alex-popescu.ourdomain.com/"  # normalised
    assert "error" not in body


def test_website_events_fill_job_status_response(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    """BE-18: website.generated and website.published as seen by GET /api/jobs."""
    client, user_id = owner
    factory = auth_app.state.session_factory
    engine = factory.kw["bind"]
    cast(Table, Profile.__table__).create(engine)
    job_id = add_job(auth_app, user_id, status="GENERATING")
    profile_id, website_id = uuid4(), uuid4()
    add_website(auth_app, website_id, user_id)
    with factory.begin() as db:
        db.add(
            Profile(
                id=profile_id, user_id=user_id, job_id=UUID(job_id), profile_data={}
            )
        )
    handler = ProcessingResultsHandler(factory, store=None)  # type: ignore[arg-type]
    common = {
        "schemaVersion": 1,
        "occurredAt": "2026-12-14T10:00:00Z",
        "jobId": job_id,
        "userId": str(user_id),
        "websiteId": str(website_id),
    }

    handler.handle(
        json.dumps(
            {
                **common,
                "eventId": str(uuid4()),
                "event": "website.generated",
                "profileId": str(profile_id),
                "status": "PREVIEW_READY",
            }
        )
    )
    body = client.get(f"/api/jobs/{job_id}").json()
    assert_contract(body)
    assert (body["status"], body["websiteId"]) == ("PREVIEW_READY", str(website_id))
    assert "slug" not in body and "url" not in body

    with factory.begin() as db:  # the publish request (BE-20) moves the job on
        job = db.get(Job, UUID(job_id))
        job.status = "PUBLISHING"
    handler.handle(
        json.dumps(
            {
                **common,
                "eventId": str(uuid4()),
                "event": "website.published",
                "slug": "alex-popescu",
                "status": "PUBLISHED",
                "url": "https://alex-popescu.ourdomain.com",
            }
        )
    )
    body = client.get(f"/api/jobs/{job_id}").json()
    assert_contract(body)
    assert body["status"] == "PUBLISHED"
    assert body["websiteId"] == str(website_id)
    assert (body["slug"], body["url"]) == (
        "alex-popescu",
        "https://alex-popescu.ourdomain.com/",  # normalised by the response model
    )


@pytest.mark.parametrize(
    ("status", "stage", "shown"),
    [
        ("PREVIEW_READY", "WEBSITE_PUBLISHING", True),
        ("PUBLISHING", "WEBSITE_PUBLISHING", False),
        ("PREVIEW_READY", None, False),
    ],
)
def test_failed_publish_error_is_returned_in_preview_ready(
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    status: str,
    stage: str | None,
    shown: bool,
) -> None:
    client, user_id = owner
    failure = (
        {
            "failed_stage": stage,
            "error_code": "PUBLISH_ASSET_ERROR",
            "error_message": "We could not publish your website. Please try again.",
            "failed_retryable": True,
        }
        if stage
        else {}
    )
    job_id = add_job(auth_app, user_id, status=status, **failure)

    body = client.get(f"/api/jobs/{job_id}").json()

    assert_contract(body)
    assert ("error" in body) is shown
    if shown:
        assert body["error"]["stage"] == "WEBSITE_PUBLISHING"


def test_job_of_a_deleted_website_is_not_found(
    auth_app: FastAPI, owner: tuple[TestClient, UUID]
) -> None:
    client, user_id = owner
    job_id = add_job(auth_app, user_id, status="PREVIEW_READY", website_id=uuid4())
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
