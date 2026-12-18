import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from proofolio_contracts.models import (
    JobStatus,
    ProfileReady,
    SourceType,
    TaskStatus,
    UnifiedProfile,
    WebsiteStatus,
)
from proofolio_db.migrations import psycopg_url
from proofolio_http_auth import sign_request
from proofolio_outbox import OutboxRelay
from psycopg import Error as PostgresError
from sqlalchemy import (
    URL,
    Connection,
    Engine,
    Table,
    create_engine,
    inspect,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy.sql.dml import Insert, Update
from website_service.config import Settings as WebsiteSettings
from website_service.db_models import WebsiteBase
from website_service.generation import Claim, GeneratedDraft, GenerationStore
from website_service.main import create_app as create_website_app
from website_service.validation import validator as website_validator

from core_backend import auth, preview
from core_backend.config import Settings
from core_backend.db_models import CoreBase, CoreOutbox, Job, Profile, User
from core_backend.ingestion import IngestedSources
from core_backend.main import _job_dispatched, create_app
from core_backend.orchestration import create_job

ROOT = Path(__file__).resolve().parents[3]
CORE = ROOT / "services" / "core-backend"
WEBSITE = ROOT / "services" / "website-service"
TABLES = {**CoreBase.metadata.tables, **WebsiteBase.metadata.tables}
CORE_TABLE_NAMES = {
    "users",
    "oauth_accounts",
    "sessions",
    "jobs",
    "job_tasks",
    "extraction_results",
    "profiles",
    "outbox",
    "dlq_seen",
}
WEBSITE_TABLE_NAMES = {"websites", "outbox", "deleted_profiles"}


@contextmanager
def fresh_database() -> Iterator[tuple[URL, Engine]]:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.fail("TEST_DATABASE_URL must point to PostgreSQL with CREATEDB access")

    admin_url = psycopg_url(dsn)
    if "dbname" in admin_url.query:
        pytest.fail("Set the maintenance database in the URL path")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    # DDL only targets this newly created, randomly named database. The database
    # named by TEST_DATABASE_URL is used solely for administration.
    name = f"proofolio_migrations_{uuid4().hex}"
    try:
        with admin.connect() as connection:
            connection.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE template0')
        try:
            url = admin_url.set(database=name)
            engine = create_engine(url, poolclass=NullPool)
            try:
                with engine.connect() as connection:
                    assert connection.scalar(text("SELECT current_database()")) == name
                yield url, engine
            finally:
                engine.dispose()
        finally:
            with admin.connect() as connection:
                connection.exec_driver_sql(f'DROP DATABASE "{name}"')
    finally:
        admin.dispose()


def run_migration(url: URL, cwd: Path, *args: str) -> None:
    # Keep connection details out of the printed command and failure output.
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    subprocess.run([sys.executable, *args], cwd=cwd, env=env, check=True)


def dev_migration(url: URL, command: str) -> None:
    run_migration(url, ROOT, str(ROOT / "scripts" / "dev.py"), command)


def revision(engine: Engine, service: str) -> str | None:
    with engine.connect() as connection:
        version = connection.scalar(
            text(f"SELECT version_num FROM public.alembic_version_{service}")
        )
    assert version is None or isinstance(version, str)
    return version


def assert_at_head(engine: Engine) -> None:
    database = inspect(engine)
    assert set(database.get_table_names(schema="core")) == CORE_TABLE_NAMES
    assert set(database.get_table_names(schema="website")) == WEBSITE_TABLE_NAMES
    assert revision(engine, "core") == "core_0004"
    assert revision(engine, "website") == "website_0002"


def test_ordered_upgrade_downgrade_and_upgrade_again() -> None:
    with fresh_database() as (url, engine):
        assert not {"core", "website"} & set(inspect(engine).get_schema_names())
        assert inspect(engine).get_table_names(schema="public") == []

        dev_migration(url, "migrate")
        assert_at_head(engine)

        run_migration(url, WEBSITE, "-m", "alembic", "downgrade", "base")
        assert "website" not in inspect(engine).get_schema_names()
        assert set(inspect(engine).get_table_names(schema="core")) == CORE_TABLE_NAMES
        assert revision(engine, "core") == "core_0004"
        assert revision(engine, "website") is None
        run_migration(url, WEBSITE, "-m", "alembic", "upgrade", "head")
        assert_at_head(engine)

        dev_migration(url, "migrate-down")
        assert not {"core", "website"} & set(inspect(engine).get_schema_names())
        assert revision(engine, "core") is None
        assert revision(engine, "website") is None

        dev_migration(url, "migrate")
        assert_at_head(engine)


@pytest.fixture(scope="module")
def migrated_engine() -> Iterator[Engine]:
    with fresh_database() as (url, engine):
        dev_migration(url, "migrate")
        yield engine


@pytest.fixture
def db(migrated_engine: Engine) -> Iterator[Connection]:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def preview_database() -> Iterator[Engine]:
    # Preview crosses two services and commits data visible to separate sessions.
    with fresh_database() as (url, engine):
        dev_migration(url, "migrate")
        yield engine


def test_preview_retrieves_a_persisted_draft_through_both_services(
    preview_database: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("CONTRACTS_DIR", str(ROOT / "contracts"))
    factory = sessionmaker(preview_database, expire_on_commit=False)
    settings = Settings()
    core = create_app(settings)
    core.state.session_factory = factory
    app = create_website_app(
        WebsiteSettings(
            database_url=settings.database_url,
            internal_service_secret=settings.internal_service_secret,
            sqs_queue_url_website_generation=settings.sqs_queue_url_website_generation,
            sqs_dlq_url_website_generation=settings.sqs_dlq_url_website_generation,
            sqs_queue_url_website_publishing=settings.sqs_queue_url_website_publishing,
            sqs_queue_url_processing_results=settings.sqs_queue_url_processing_results,
        )
    )
    app.state.session_factory = factory
    internal = TestClient(app)
    calls: list[httpx.Response] = []

    def forward(request: httpx.Request) -> httpx.Response:
        received = internal.request(
            request.method,
            str(request.url),
            headers=request.headers.multi_items(),
            content=request.content,
        )
        response = httpx.Response(
            received.status_code,
            headers=received.headers.multi_items(),
            content=received.content,
        )
        calls.append(response)
        return response

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(forward)),
    )
    public = TestClient(core, base_url="https://localhost")
    login = public.post("/auth/test-login")
    assert login.status_code == 200
    actor = UUID(login.json()["userId"])
    job_id, profile_id, stranger = uuid4(), uuid4(), uuid4()
    with factory.begin() as db:
        db.add(User(id=stranger, email="preview-stranger@example.com", name="Stranger"))
        db.add(
            Job(id=job_id, user_id=actor, template_id="classic", status="GENERATING")
        )
        db.flush()
        db.add(Profile(id=profile_id, user_id=actor, job_id=job_id, profile_data={}))

    ready = ProfileReady(
        schemaVersion=1,
        eventId=uuid4(),
        event="profile.ready",
        occurredAt=datetime.now(UTC),
        jobId=str(job_id),
        userId=str(actor),
        profileId=str(profile_id),
        templateId="classic",
    )
    store = GenerationStore(factory)
    claim = store.claim(ready)
    assert isinstance(claim, Claim)
    target = f"/api/websites/{claim.lease.website_id}/preview"

    not_ready = public.get(target)
    assert not_ready.status_code == calls[-1].status_code == 409
    assert not_ready.json()["error"]["code"] == "NOT_READY"
    website_validator("http/error-response").validate(calls[-1].json())

    draft = json.loads(
        (ROOT / "contracts/examples/website-draft.json").read_text(encoding="utf-8")
    )
    assert store.finish(claim.lease, ready, GeneratedDraft("2.0.0", draft))

    response = public.get(target, headers={"X-Request-Id": "be17-postgres-preview"})
    assert response.status_code == calls[-1].status_code == 200
    assert response.headers["X-Request-Id"] == calls[-1].headers["X-Request-Id"]
    assert response.json() == calls[-1].json() == {
        "schemaVersion": 1,
        "websiteId": str(claim.lease.website_id),
        "profileId": str(profile_id),
        "templateId": "classic",
        "templateVersion": "2.0.0",
        "status": "PREVIEW_READY",
        "content": draft["content"],
    }
    website_validator("http/website-preview").validate(response.json())

    timestamp = str(int(time.time()))
    missing_website = uuid4()
    for website_id, signed_actor in (
        (claim.lease.website_id, stranger),
        (missing_website, actor),
    ):
        internal_target = f"/internal/websites/{website_id}/preview"
        denied = internal.get(
            internal_target,
            headers={
                "X-Service-Timestamp": timestamp,
                "X-Actor-User-Id": str(signed_actor),
                "X-Service-Signature": sign_request(
                    settings.internal_service_secret.get_secret_value(),
                    "GET",
                    internal_target,
                    timestamp,
                    b"",
                    str(signed_actor),
                ),
            },
        )
        assert denied.status_code == 404
        assert denied.json()["error"]["code"] == "NOT_FOUND"
        website_validator("http/error-response").validate(denied.json())


def test_auth_uses_migrated_postgres_and_reuses_identity(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    example = ROOT / ".env.example"
    for line in example.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, value = line.split("=", 1)
            monkeypatch.setenv(key, value)
    monkeypatch.setenv(
        "DATABASE_URL",
        migrated_engine.url.set(drivername="postgresql").render_as_string(
            hide_password=False
        ),
    )
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "test-client")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(
        auth,
        "_fetch_identity",
        lambda provider, code, verifier, settings: {
            "id": "be-10-postgres-test",
            "name": "Test User",
            "email": "auth-test@example.com",
            "avatarUrl": "",
        },
    )
    app = create_app(Settings())
    try:
        with TestClient(app, base_url="https://localhost") as client:
            missing = client.get("/auth/me")
            assert missing.status_code == 401
            assert missing.json()["error"]["code"] == "UNAUTHENTICATED"
            user_ids = []
            for _ in range(2):
                start = client.get("/auth/github/start", follow_redirects=False)
                assert start.status_code == 307
                state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
                callback = client.get(
                    "/auth/github/callback",
                    params={"code": "mock", "state": state},
                    follow_redirects=False,
                )
                assert callback.status_code == 307
                me = client.get("/auth/me")
                assert me.status_code == 200
                user_ids.append(me.json()["user"]["id"])
            assert user_ids[0] == user_ids[1]
    finally:
        if hasattr(app.state, "session_factory"):
            app.state.session_factory.kw["bind"].dispose()
    with migrated_engine.connect() as connection:
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM core.oauth_accounts "
                    "WHERE provider = 'github' "
                    "AND provider_user_id = 'be-10-postgres-test'"
                )
            )
            == 1
        )


def insert_id(db: Connection, table: Table, **values: object) -> UUID:
    result = db.scalar(table.insert().values(**values).returning(table.c.id))
    assert isinstance(result, UUID)
    return result


@pytest.fixture
def user_id(db: Connection) -> UUID:
    return insert_id(
        db, TABLES["core.users"], email="test@example.com", name="Example User"
    )


@pytest.fixture
def job_id(db: Connection, user_id: UUID) -> UUID:
    return insert_id(
        db,
        TABLES["core.jobs"],
        user_id=user_id,
        template_id="classic",
        status=JobStatus.QUEUED,
    )


@pytest.fixture
def task_id(db: Connection, job_id: UUID) -> UUID:
    return insert_id(
        db,
        TABLES["core.job_tasks"],
        job_id=job_id,
        source_type=SourceType.CV,
        status=TaskStatus.PENDING,
    )


@pytest.fixture
def profile_data() -> dict[str, object]:
    fixture = ROOT / "contracts" / "examples" / "unified-profile.json"
    return UnifiedProfile.model_validate_json(
        fixture.read_text(encoding="utf-8")
    ).model_dump(mode="json", exclude_none=True)


@pytest.fixture
def profile_id(
    db: Connection, user_id: UUID, job_id: UUID, profile_data: dict[str, object]
) -> UUID:
    return insert_id(
        db,
        TABLES["core.profiles"],
        user_id=user_id,
        job_id=job_id,
        profile_data=profile_data,
    )


def rejects(
    db: Connection, statement: Insert | Update, sqlstate: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError) as caught, db.begin_nested():
        db.execute(statement)
    error = caught.value.orig
    assert isinstance(error, PostgresError)
    assert error.sqlstate == sqlstate
    assert error.diag.constraint_name == constraint


@pytest.fixture
def website_row(user_id: UUID, profile_id: UUID) -> dict[str, object]:
    return {
        "user_id": user_id,
        "profile_id": profile_id,
        "template_id": "classic",
        "status": WebsiteStatus.GENERATING,
    }


@pytest.fixture
def other_profile_id(
    db: Connection, user_id: UUID, profile_data: dict[str, object]
) -> UUID:
    job = insert_id(
        db,
        TABLES["core.jobs"],
        user_id=user_id,
        template_id="classic",
        status=JobStatus.QUEUED,
    )
    return insert_id(
        db,
        TABLES["core.profiles"],
        user_id=user_id,
        job_id=job,
        profile_data=profile_data,
    )


def test_duplicate_nonnull_slug_fails(
    db: Connection, website_row: dict[str, object], other_profile_id: UUID
) -> None:
    insert = TABLES["website.websites"].insert().values(**website_row, slug="portfolio")
    db.execute(insert)
    rejects(db, insert.values(profile_id=other_profile_id), "23505", "uq_websites_slug")


def test_same_profile_cannot_have_two_websites(
    db: Connection, website_row: dict[str, object]
) -> None:
    insert = TABLES["website.websites"].insert().values(**website_row)
    db.execute(insert)
    rejects(db, insert, "23505", "uq_websites_profile_id")


def test_generation_claims_allow_multiple_null_slugs(
    db: Connection, website_row: dict[str, object], other_profile_id: UUID
) -> None:
    websites = TABLES["website.websites"]
    insert = websites.insert().values(**website_row)
    db.execute(insert)
    db.execute(insert.values(profile_id=other_profile_id))
    assert db.execute(
        websites.select().with_only_columns(websites.c.slug)
    ).scalars().all() == [None, None]


def test_second_profile_for_job_fails(
    db: Connection,
    user_id: UUID,
    job_id: UUID,
    profile_id: UUID,
    profile_data: dict[str, object],
) -> None:
    insert = (
        TABLES["core.profiles"]
        .insert()
        .values(user_id=user_id, job_id=job_id, profile_data=profile_data)
    )
    rejects(db, insert, "23505", "uq_profiles_job_id")


def test_second_task_for_source_fails(
    db: Connection, job_id: UUID, task_id: UUID
) -> None:
    insert = (
        TABLES["core.job_tasks"]
        .insert()
        .values(job_id=job_id, source_type=SourceType.CV, status=TaskStatus.PENDING)
    )
    rejects(db, insert, "23505", "uq_job_tasks_job_source")
    db.execute(insert.values(source_type=SourceType.GITHUB))


def test_duplicate_oauth_identity_fails(db: Connection, user_id: UUID) -> None:
    insert = (
        TABLES["core.oauth_accounts"]
        .insert()
        .values(user_id=user_id, provider="github", provider_user_id="remote-1")
    )
    db.execute(insert)
    rejects(db, insert, "23505", "uq_oauth_accounts_provider_identity")
    db.execute(insert.values(provider="google"))


def test_second_extraction_result_for_task_fails(db: Connection, task_id: UUID) -> None:
    insert = (
        TABLES["core.extraction_results"]
        .insert()
        .values(
            job_task_id=task_id,
            source_type=SourceType.CV,
            result_s3_key="user/job/task/1.json",
        )
    )
    db.execute(insert)
    rejects(
        db,
        insert.values(result_s3_key="user/job/task/2.json"),
        "23505",
        "uq_extraction_results_job_task_id",
    )


def test_duplicate_dlq_record_fails(db: Connection) -> None:
    insert = (
        TABLES["core.dlq_seen"]
        .insert()
        .values(dlq_name="cv-extraction-dlq", message_id="id-1")
    )
    db.execute(insert)
    rejects(db, insert, "23505", "pk_dlq_seen")
    db.execute(insert.values(dlq_name="github-analysis-dlq"))


@pytest.mark.parametrize("column", ["user_id", "profile_id"])
def test_website_foreign_keys(
    db: Connection, website_row: dict[str, object], column: str
) -> None:
    values = {**website_row, column: uuid4()}
    rejects(
        db,
        TABLES["website.websites"].insert().values(**values),
        "23503",
        f"fk_websites_{column}",
    )


@pytest.mark.parametrize(
    ("table_name", "column", "constraint"),
    [
        ("oauth_accounts", "user_id", "fk_oauth_accounts_user_id"),
        ("sessions", "user_id", "fk_sessions_user_id"),
        ("jobs", "user_id", "fk_jobs_user_id"),
        ("job_tasks", "job_id", "fk_job_tasks_job_id"),
        ("extraction_results", "job_task_id", "fk_extraction_results_job_task_id"),
        ("profiles", "user_id", "fk_profiles_user_id"),
        ("profiles", "job_id", "fk_profiles_job_id"),
    ],
)
def test_core_foreign_keys(
    db: Connection,
    user_id: UUID,
    job_id: UUID,
    task_id: UUID,
    profile_data: dict[str, object],
    table_name: str,
    column: str,
    constraint: str,
) -> None:
    values: dict[str, dict[str, object]] = {
        "oauth_accounts": {
            "user_id": user_id,
            "provider": "github",
            "provider_user_id": "1",
        },
        "sessions": {
            "id": "a" * 64,
            "user_id": user_id,
            "csrf_token": "example-csrf",
            "expires_at": datetime(2030, 1, 1, tzinfo=UTC),
        },
        "jobs": {
            "user_id": user_id,
            "template_id": "classic",
            "status": JobStatus.QUEUED,
        },
        "job_tasks": {
            "job_id": job_id,
            "source_type": SourceType.GITHUB,
            "status": TaskStatus.PENDING,
        },
        "extraction_results": {
            "job_task_id": task_id,
            "source_type": SourceType.CV,
            "result_s3_key": "user/job/task/1.json",
        },
        "profiles": {
            "user_id": user_id,
            "job_id": job_id,
            "profile_data": profile_data,
        },
    }
    values[table_name][column] = uuid4()
    insert = TABLES[f"core.{table_name}"].insert().values(**values[table_name])
    rejects(db, insert, "23503", constraint)


@pytest.mark.parametrize(
    ("table_name", "column", "value"),
    [
        ("core.jobs", "status", "INVALID"),
        ("core.jobs", "failed_stage", "INVALID"),
        ("core.jobs", "error_code", "INVALID"),
        ("core.job_tasks", "status", "INVALID"),
        ("core.job_tasks", "source_type", "INVALID"),
        ("core.job_tasks", "error_code", "INVALID"),
        ("core.job_tasks", "attempt", 0),
        ("core.extraction_results", "source_type", "INVALID"),
        ("website.websites", "status", "INVALID"),
        ("website.websites", "error_code", "INVALID"),
        ("core.oauth_accounts", "provider", "INVALID"),
    ],
)
def test_domain_values(
    db: Connection,
    user_id: UUID,
    job_id: UUID,
    task_id: UUID,
    website_row: dict[str, object],
    table_name: str,
    column: str,
    value: object,
) -> None:
    rows: dict[str, dict[str, object]] = {
        "core.jobs": {
            "user_id": user_id,
            "template_id": "classic",
            "status": JobStatus.QUEUED,
        },
        "core.job_tasks": {
            "job_id": job_id,
            "source_type": SourceType.GITHUB,
            "status": TaskStatus.PENDING,
        },
        "core.extraction_results": {
            "job_task_id": task_id,
            "source_type": SourceType.CV,
            "result_s3_key": "user/job/task/1.json",
        },
        "website.websites": website_row,
        "core.oauth_accounts": {
            "user_id": user_id,
            "provider": "github",
            "provider_user_id": "1",
        },
    }
    values = {**rows[table_name], column: value}
    constraint = f"ck_{table_name.split('.')[1]}_{column}"
    rejects(db, TABLES[table_name].insert().values(**values), "23514", constraint)


def test_default_job_warnings_and_task_attempt(
    db: Connection, job_id: UUID, task_id: UUID
) -> None:
    jobs = TABLES["core.jobs"]
    tasks = TABLES["core.job_tasks"]
    job = db.execute(jobs.select().where(jobs.c.id == job_id)).one()
    assert job.warnings == []
    assert job.website_id is None
    assert db.execute(tasks.select().where(tasks.c.id == task_id)).one().attempt == 1
    rejects(
        db,
        jobs.update().where(jobs.c.id == job_id).values(warnings={}),
        "23514",
        "ck_jobs_warnings_array",
    )


def test_outboxes_are_independent(db: Connection) -> None:
    for schema, queue, event in (
        ("core", "website-generation", "profile.ready"),
        ("website", "website-publishing", "website.publish.requested"),
    ):
        outbox = TABLES[f"{schema}.outbox"]
        db.execute(
            outbox.insert().values(
                queue=queue, event_type=event, payload={"schemaVersion": 1}
            )
        )
        row = db.execute(outbox.select()).one()
        assert row.queue == queue
        assert row.event_type == event
        assert row.sent_at is None


def test_concurrent_relays_advance_job_after_all_events(
    migrated_engine: Engine,
) -> None:
    factory = sessionmaker(migrated_engine, expire_on_commit=False)
    user_id, job_id = uuid4(), uuid4()
    with factory.begin() as session:
        session.add(
            User(id=user_id, email=f"relay-{user_id}@example.com", name="Relay Test")
        )
    create_job(
        IngestedSources(user_id, job_id, "classic", "u/j/cv.pdf", "alex", None),
        factory,
    )

    class FakeSqs:
        def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
            assert QueueUrl in {"cv", "github"}
            assert MessageBody

    barrier = Barrier(2)

    def after_send(session: Session, row: CoreOutbox) -> None:
        # Both transactions have locked distinct outbox rows before either
        # checks whether the job is fully dispatched.
        barrier.wait(timeout=30)
        _job_dispatched(session, row)

    urls = {"cv-extraction": "cv", "github-analysis": "github"}
    relays = [
        OutboxRelay(factory, CoreOutbox, urls, FakeSqs(), after_send) for _ in range(2)
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(relay.run_once) for relay in relays]
        assert all(future.result(timeout=40) for future in futures)
    assert all(not relay.retry_after for relay in relays)
    with factory() as session:
        job = session.get(Job, job_id)
        assert job is not None and job.status == "PROCESSING"
        rows = session.scalars(
            select(CoreOutbox).where(
                CoreOutbox.payload["jobId"].as_string() == str(job_id)
            )
        ).all()
        assert len(rows) == 2
        assert all(row.sent_at is not None for row in rows)
