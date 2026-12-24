"""Verify publication against the migrated PostgreSQL schemas."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from proofolio_contracts.models import ProfileReady
from proofolio_http_auth import sign_request
from proofolio_outbox import OutboxRelay
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr
from sqlalchemy import Engine, event, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from test_migrations import dev_migration, fresh_database
from website_service.config import Settings as WebsiteSettings
from website_service.db_models import Website, WebsiteOutbox
from website_service.generation import GenerationStore
from website_service.main import create_app as create_website_app
from website_service.publish import PUBLISH_QUEUE

from core_backend import preview
from core_backend.auth import _create_session
from core_backend.config import Settings
from core_backend.db_models import Job, Profile, User
from core_backend.main import create_app
from core_backend.orchestration import _schema_validator
from core_backend.results import Outcome, ProcessingResultsHandler, ResultStore

ROOT = Path(__file__).resolve().parents[3]
SECRET = "publish-db-test"
DRAFT = {
    "schemaVersion": 1,
    "content": {
        "sections": [{"id": "hero", "type": "HERO", "data": {"title": "Portfolio"}}]
    },
}


@dataclass(frozen=True)
class Actor:
    id: UUID
    cookie: str
    csrf: str


@dataclass(frozen=True)
class Site:
    id: UUID
    job_id: UUID
    actor: Actor


@pytest.fixture(scope="module")
def publish_engine() -> Iterator[Engine]:
    with fresh_database() as (url, engine):
        dev_migration(url, "migrate")
        yield engine


@pytest.fixture
def factory(publish_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(publish_engine, expire_on_commit=False)


@pytest.fixture
def internal(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    monkeypatch.setenv("CONTRACTS_DIR", str(ROOT / "contracts"))
    app = create_website_app(
        WebsiteSettings(
            database_url=PostgresDsn("postgresql://localhost/proofolio"),
            internal_service_secret=SecretStr(SECRET),
            sqs_queue_url_website_generation=AnyHttpUrl("http://website/generation"),
            sqs_dlq_url_website_generation=AnyHttpUrl("http://website/generation-dlq"),
            sqs_queue_url_website_publishing=AnyHttpUrl("http://website/publishing"),
            sqs_queue_url_processing_results=AnyHttpUrl("http://website/results"),
        )
    )
    app.state.session_factory = factory
    return TestClient(app)


def new_actor(factory: sessionmaker[Session]) -> Actor:
    with factory() as db:
        user = User(id=uuid4(), email=f"{uuid4()}@example.com", name="Owner")
        db.add(user)
        db.flush()
        cookie, session = _create_session(db, user)
        return Actor(user.id, cookie, session.csrf_token)


def new_site(
    factory: sessionmaker[Session],
    actor: Actor | None = None,
    *,
    slug: str | None = None,
    status: str = "PREVIEW_READY",
    job_status: str | None = None,
    age_days: int = 0,
) -> Site:
    actor = actor or new_actor(factory)
    site = Site(uuid4(), uuid4(), actor)
    profile_id = uuid4()
    with factory.begin() as db:
        db.add(
            Job(
                id=site.job_id,
                website_id=site.id,
                user_id=actor.id,
                template_id="classic",
                status=job_status or status,
            )
        )
        db.flush()
        db.add(
            Profile(
                id=profile_id, user_id=actor.id, job_id=site.job_id, profile_data={}
            )
        )
        db.flush()
        db.add(
            Website(
                id=site.id,
                user_id=actor.id,
                profile_id=profile_id,
                template_id="classic",
                template_version="1.0.0",
                draft_content=DRAFT,
                slug=slug,
                status=status,
                created_at=datetime.now(UTC) - timedelta(days=age_days),
                published_url=f"https://{slug}.example.com"
                if status == "PUBLISHED"
                else None,
            )
        )
    return site


def request_publish(
    internal: TestClient, site: Site, slug: str, actor: Actor | None = None
) -> tuple[int, dict[str, Any]]:
    target = f"/internal/websites/{site.id}/publish"
    actor_id = str((actor or site.actor).id)
    timestamp = str(int(time.time()))
    body = json.dumps({"slug": slug}).encode()
    response = internal.post(
        target,
        content=body,
        headers={
            "X-Actor-User-Id": actor_id,
            "X-Service-Timestamp": timestamp,
            "X-Service-Signature": sign_request(
                SECRET, "POST", target, timestamp, body, actor_id
            ),
        },
    )
    return response.status_code, response.json()


def state(factory: sessionmaker[Session], site: Site) -> tuple[str, str, str | None]:
    with factory() as db:
        job = db.get_one(Job, site.job_id)
        website = db.get_one(Website, site.id)
        return job.status, website.status, website.slug


def events(factory: sessionmaker[Session], site: Site) -> list[WebsiteOutbox]:
    with factory() as db:
        return list(
            db.scalars(
                select(WebsiteOutbox)
                .where(WebsiteOutbox.payload["websiteId"].as_string() == str(site.id))
                .order_by(WebsiteOutbox.created_at, WebsiteOutbox.id)
            )
        )


@pytest.mark.parametrize("slug", ["a", "a" * 63, "a--5"])
def test_publish_accepts_valid_slug_boundaries(
    internal: TestClient, factory: sessionmaker[Session], slug: str
) -> None:
    site = new_site(factory)
    assert request_publish(internal, site, slug) == (
        202,
        {"websiteId": str(site.id), "slug": slug, "status": "PUBLISHING"},
    )
    assert state(factory, site) == ("PUBLISHING", "PUBLISHING", slug)
    (event,) = events(factory, site)
    assert event.queue == PUBLISH_QUEUE
    _schema_validator("events", "website.publish.requested").validate(event.payload)


@pytest.mark.parametrize("same_site", [False, True])
def test_parallel_publishes_allocate_one_slug_and_enqueue_once(
    internal: TestClient,
    factory: sessionmaker[Session],
    publish_engine: Engine,
    same_site: bool,
) -> None:
    first = new_site(factory)
    second = first if same_site else new_site(factory)
    slug = f"parallel-{uuid4().hex}"
    start = Barrier(2)
    before_job = Barrier(2)

    def wait_before_job(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "SELECT core.begin_website_publish" in statement:
            before_job.wait(timeout=10)

    def publish(site: Site) -> tuple[int, dict[str, Any]]:
        start.wait(timeout=10)
        return request_publish(internal, site, slug)

    if not same_site:
        event.listen(publish_engine, "before_cursor_execute", wait_before_job)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(publish, (first, second)))
    finally:
        if not same_site:
            event.remove(publish_engine, "before_cursor_execute", wait_before_job)

    if same_site:
        assert results[0] == results[1]
        assert results[0][0] == 202
        assert len(events(factory, first)) == 1
    else:
        winner = next(
            site for site, (status, _) in zip((first, second), results) if status == 202
        )
        loser = first if winner == second else second
        assert sorted(status for status, _ in results) == [202, 409]
        assert (
            next(body for status, body in results if status == 409)["error"]["code"]
            == "SLUG_TAKEN"
        )
        assert state(factory, winner) == ("PUBLISHING", "PUBLISHING", slug)
        assert state(factory, loser) == ("PREVIEW_READY", "PREVIEW_READY", None)
        assert len(events(factory, winner)) == 1
        assert not events(factory, loser)


def test_takeover_and_rename_rules(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    slug = f"transfer-{uuid4().hex}"
    old = new_site(factory, slug=slug, status="PUBLISHED", age_days=2)
    new = new_site(factory, old.actor)
    stranger = new_site(factory)
    older = new_site(factory, old.actor, age_days=3)
    status, original = request_publish(internal, old, slug)
    assert status == 200 and original["url"] == f"https://{slug}.example.com"
    assert (
        request_publish(internal, old, "rename")[1]["error"]["code"] == "SLUG_CONFLICT"
    )
    assert request_publish(internal, old, slug, stranger.actor)[0] == 404
    assert request_publish(internal, stranger, slug)[1]["error"]["code"] == "SLUG_TAKEN"
    assert request_publish(internal, older, slug)[1]["error"]["code"] == "SLUG_TAKEN"

    assert request_publish(internal, new, slug)[0] == 202
    assert state(factory, old) == ("PUBLISHED", "UNPUBLISHED", None)
    assert state(factory, new) == ("PUBLISHING", "PUBLISHING", slug)
    assert not events(factory, old)
    assert len(events(factory, new)) == 1


def test_outbox_failure_rolls_back_takeover_and_job_transition(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    slug = f"rollback-{uuid4().hex}"
    old = new_site(factory, slug=slug, status="PUBLISHED", age_days=1)
    new = new_site(factory, old.actor)
    with factory.begin() as db:
        db.execute(
            text(
                "ALTER TABLE website.outbox ADD CONSTRAINT be20_reject_outbox "
                f"CHECK (payload->>'websiteId' <> '{new.id}') NOT VALID"
            )
        )
    status, body = request_publish(internal, new, slug)
    assert (status, body["error"]["code"]) == (500, "INTERNAL_ERROR")
    assert state(factory, old) == ("PUBLISHED", "PUBLISHED", slug)
    assert state(factory, new) == ("PREVIEW_READY", "PREVIEW_READY", None)
    assert not events(factory, new)


def test_website_remains_unchanged_when_the_core_job_is_not_ready(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory, job_status="GENERATING")
    status, body = request_publish(internal, site, "blocked")
    assert (status, body["error"]["code"]) == (409, "NOT_READY")
    assert state(factory, site) == ("GENERATING", "PREVIEW_READY", None)
    assert not events(factory, site)


def test_core_function_rejects_mismatched_ids_and_has_no_public_execute(
    factory: sessionmaker[Session],
) -> None:
    site = new_site(factory)
    call = text("SELECT core.begin_website_publish(:job, :actor, :website)")
    with factory.begin() as db:
        assert db.scalar(
            text(
                "SELECT NOT EXISTS (SELECT 1 FROM pg_catalog.pg_proc AS p "
                "CROSS JOIN LATERAL pg_catalog.aclexplode("
                "COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))) AS acl "
                "WHERE p.oid = "
                "'core.begin_website_publish(uuid,uuid,uuid)'::regprocedure "
                "AND acl.grantee = 0 AND acl.privilege_type = 'EXECUTE')"
            )
        )
        for job, actor, website in (
            (uuid4(), site.actor.id, site.id),
            (site.job_id, uuid4(), site.id),
            (site.job_id, site.actor.id, uuid4()),
        ):
            assert (
                db.scalar(call, {"job": job, "actor": actor, "website": website})
                is False
            )
        valid = {"job": site.job_id, "actor": site.actor.id, "website": site.id}
        assert db.scalar(call, valid) is True
        assert db.scalar(call, valid) is False
    assert state(factory, site) == ("PUBLISHING", "PREVIEW_READY", None)


def test_website_role_executes_routine_without_core_table_write(
    publish_engine: Engine, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory)
    role = f"be20_exec_{uuid4().hex}"
    with publish_engine.connect() as db:
        with db.begin() as txn:
            if not db.scalar(
                text(
                    "SELECT rolsuper OR rolcreaterole FROM pg_catalog.pg_roles "
                    "WHERE rolname = current_user"
                )
            ):
                pytest.skip("Role isolation test requires PostgreSQL CREATEROLE")
            db.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN")
            db.exec_driver_sql(f"GRANT USAGE ON SCHEMA core TO {role}")
            routine = "core.begin_website_publish(uuid,uuid,uuid)"
            db.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {routine} TO {role}")
            db.exec_driver_sql(f"SET LOCAL ROLE {role}")
            assert (
                db.scalar(
                    text(
                        "SELECT pg_catalog.has_column_privilege("
                        "'core.jobs', 'status', 'UPDATE')"
                    )
                )
                is False
            )
            assert (
                db.scalar(
                    text("SELECT core.begin_website_publish(:job, :actor, :website)"),
                    {"job": site.job_id, "actor": site.actor.id, "website": site.id},
                )
                is True
            )
            txn.rollback()
    assert state(factory, site)[0] == "PREVIEW_READY"


def test_public_publish_relay_failure_retry_and_job_status(
    internal: TestClient,
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = new_site(factory)
    slug = f"retry-{uuid4().hex}"
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            monkeypatch.setenv(*line.split("=", 1))
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", SECRET)
    app = create_app(Settings())
    app.state.session_factory = factory
    public = TestClient(app, base_url="https://localhost")
    public.cookies.set("pf_session", site.actor.cookie)

    def forward(request: httpx.Request) -> httpx.Response:
        received = internal.request(
            request.method,
            str(request.url),
            headers=request.headers.multi_items(),
            content=request.content,
        )
        return httpx.Response(
            received.status_code,
            headers=received.headers.multi_items(),
            content=received.content,
        )

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(forward)),
    )

    class FakePublisherQueue:
        def __init__(self) -> None:
            self.messages: list[dict[str, Any]] = []

        def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
            assert QueueUrl == PUBLISH_QUEUE
            message = json.loads(MessageBody)
            _schema_validator("events", "website.publish.requested").validate(message)
            if message["websiteId"] == str(site.id):
                self.messages.append(message)

    queue = FakePublisherQueue()
    relay = OutboxRelay(factory, WebsiteOutbox, {PUBLISH_QUEUE: PUBLISH_QUEUE}, queue)
    target = f"/api/websites/{site.id}/publish"
    job = f"/api/jobs/{site.job_id}"
    headers = {"X-CSRF-Token": site.actor.csrf}
    first = public.post(target, json={"slug": slug}, headers=headers)
    assert first.status_code == 202
    _schema_validator("http", "publish-response").validate(first.json())
    assert public.get(job).json()["status"] == "PUBLISHING"
    assert (
        public.post(target, json={"slug": slug}, headers=headers).json() == first.json()
    )
    while relay.run_once():
        pass
    assert len(queue.messages) == 1

    # Simulate the durable failure outcomes owned by BE-21 and BE-19.
    with factory.begin() as db:
        db.execute(
            update(Website)
            .where(Website.id == site.id)
            .values(
                status="PUBLISH_FAILED",
                error_code="PUBLISH_ASSET_ERROR",
                error_message="Try again.",
            )
        )
        db.execute(
            update(Job).where(Job.id == site.job_id).values(status="PREVIEW_READY")
        )
    assert state(factory, site) == ("PREVIEW_READY", "PUBLISH_FAILED", slug)
    assert public.get(job).json()["status"] == "PREVIEW_READY"
    with factory() as db:
        assert db.get_one(Website, site.id).draft_content == DRAFT
    assert public.post(target, json={"slug": slug}, headers=headers).status_code == 202
    while relay.run_once():
        pass
    assert len(queue.messages) == 2
    assert queue.messages[0]["eventId"] != queue.messages[1]["eventId"]
    assert all(row.sent_at for row in events(factory, site))

    url = f"https://{slug}.example.com"
    with factory.begin() as db:
        db.execute(
            update(Website)
            .where(Website.id == site.id)
            .values(status="PUBLISHED", published_url=url)
        )
    result = {
        "schemaVersion": 1,
        "event": "website.published",
        "eventId": str(uuid4()),
        "occurredAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "jobId": str(site.job_id),
        "websiteId": str(site.id),
        "userId": str(site.actor.id),
        "slug": slug,
        "url": url,
        "status": "PUBLISHED",
    }
    handler = ProcessingResultsHandler(factory, cast(ResultStore, None))
    assert handler.handle(json.dumps(result)) is Outcome.APPLIED
    assert public.get(job).json()["url"] == url + "/"
    done = public.post(target, json={"slug": slug}, headers=headers)
    assert done.status_code == 200
    assert done.json() == {
        "websiteId": str(site.id),
        "slug": slug,
        "status": "PUBLISHED",
        "url": url,
    }
    assert len(events(factory, site)) == 2


class RecordingStorage:
    def __init__(self, fail: bool = False) -> None:
        self.deleted: list[str] = []
        self.fail = fail

    def delete(self, slug: str) -> None:
        if self.fail:
            raise ClientError({"Error": {"Code": "500"}}, "DeleteObject")
        self.deleted.append(slug)


def manage(internal: TestClient, site: Site, method: str, suffix: str = "") -> Any:
    path = f"/internal/websites/{site.id}{suffix}"
    timestamp = str(int(time.time()))
    actor = str(site.actor.id)
    return internal.request(
        method,
        path,
        headers={
            "X-Service-Timestamp": timestamp,
            "X-Actor-User-Id": actor,
            "X-Service-Signature": sign_request(
                SECRET, method, path, timestamp, b"", actor
            ),
        },
    )


def make_published(factory: sessionmaker[Session], site: Site, slug: str) -> None:
    with factory.begin() as db:
        db.execute(
            text(
                "UPDATE website.websites SET status = 'PUBLISHED', slug = :slug, "
                "published_url = :url, s3_path = :path WHERE id = :id"
            ),
            {
                "slug": slug,
                "url": f"https://{slug}.localtest.me",
                "path": f"{slug}/",
                "id": site.id,
            },
        )
        db.execute(
            text("UPDATE core.jobs SET status = 'PUBLISHED' WHERE id = :id"),
            {"id": site.job_id},
        )


def test_unpublish_returns_to_draft_and_only_the_same_slug_can_be_republished(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory)
    slug = f"off-{uuid4().hex}"
    make_published(factory, site, slug)
    storage = RecordingStorage(fail=True)
    internal.app.state.site_storage = storage  # type: ignore[attr-defined]

    assert manage(internal, site, "POST", "/unpublish").status_code == 503
    assert state(factory, site) == ("PUBLISHED", "PUBLISHED", slug)

    storage.fail = False
    response = manage(internal, site, "POST", "/unpublish")
    assert response.status_code == 200
    assert response.json() == {
        "websiteId": str(site.id),
        "slug": slug,
        "status": "PREVIEW_READY",
    }
    assert storage.deleted == [slug]
    assert state(factory, site) == ("PREVIEW_READY", "PREVIEW_READY", slug)
    assert manage(internal, site, "POST", "/unpublish").status_code == 409

    status, body = request_publish(internal, site, f"new-{uuid4().hex}")
    assert (status, body["error"]["code"]) == (409, "SLUG_CONFLICT")
    assert request_publish(internal, site, slug)[0] == 202


def test_delete_removes_the_row_and_files_but_not_while_busy(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory)
    slug = f"gone-{uuid4().hex}"
    storage = RecordingStorage()
    internal.app.state.site_storage = storage  # type: ignore[attr-defined]
    assert request_publish(internal, site, slug)[0] == 202
    assert manage(internal, site, "DELETE").status_code == 409

    make_published(factory, site, slug)
    other = Site(site.id, site.job_id, new_actor(factory))
    assert manage(internal, other, "DELETE").status_code == 404
    assert manage(internal, site, "DELETE").status_code == 204
    assert storage.deleted == [slug]
    assert manage(internal, site, "DELETE").status_code == 404


@pytest.mark.parametrize("holder_status", ["PREVIEW_READY", "PUBLISH_FAILED"])
def test_takeover_leaves_an_unpublished_draft_editable(
    internal: TestClient, factory: sessionmaker[Session], holder_status: str
) -> None:
    actor = new_actor(factory)
    slug = f"moved-{uuid4().hex}"
    older = new_site(factory, actor, age_days=1)
    make_published(factory, older, slug)
    with factory.begin() as db:
        db.execute(
            update(Website).where(Website.id == older.id).values(status=holder_status)
        )
    newer = new_site(factory, actor)
    assert request_publish(internal, newer, slug)[0] == 202
    with factory() as db:
        row = db.get_one(Website, older.id)
        assert (row.status, row.slug, row.published_url) == (holder_status, None, None)


def test_section_edit_from_an_outdated_copy_is_a_conflict(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory)
    path = f"/internal/websites/{site.id}/sections/hero"

    def save(title: str, base: str) -> Any:
        body = json.dumps({"data": {"title": title}, "baseData": {"title": base}})
        timestamp, actor = str(int(time.time())), str(site.actor.id)
        signature = sign_request(SECRET, "PUT", path, timestamp, body.encode(), actor)
        return internal.put(
            path,
            content=body,
            headers={
                "X-Service-Timestamp": timestamp,
                "X-Actor-User-Id": actor,
                "X-Service-Signature": signature,
            },
        )

    assert save("First tab", "Portfolio").status_code == 200
    stale = save("Second tab", "Portfolio")
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "EDIT_CONFLICT")
    assert save("First tab", "Portfolio").status_code == 200  # a repeated save
    assert save("Second tab", "First tab").status_code == 200


def test_late_profile_ready_does_not_recreate_a_deleted_website(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory)
    with factory() as db:
        profile_id = db.get_one(Website, site.id).profile_id
    internal.app.state.site_storage = RecordingStorage()  # type: ignore[attr-defined]
    assert manage(internal, site, "DELETE").status_code == 204

    event_ = ProfileReady.model_validate(
        {
            "schemaVersion": 1,
            "event": "profile.ready",
            "eventId": str(uuid4()),
            "occurredAt": datetime.now(UTC).isoformat(),
            "jobId": str(site.job_id),
            "userId": str(site.actor.id),
            "profileId": str(profile_id),
            "templateId": "classic",
        }
    )
    assert GenerationStore(factory).claim(event_) is None
    with factory() as db:
        same_profile = select(Website).where(Website.profile_id == profile_id)
        assert db.scalar(same_profile) is None
