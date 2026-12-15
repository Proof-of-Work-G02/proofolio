import json
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier, Condition, Event
from uuid import UUID, uuid4

import pytest
from proofolio_contracts.models import (
    HeroSectionData,
    ProfileReady,
    TemplateManifest,
    UnifiedProfile,
    WebsiteDraft,
)
from proofolio_db.migrations import psycopg_url
from proofolio_outbox import OutboxRelay
from proofolio_templates import latest_templates
from sqlalchemy import create_engine, event, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from website_service import consumer
from website_service.consumer import Generator, ProfileReadyConsumer
from website_service.db_models import Website, WebsiteOutbox
from website_service.generation import RESULTS_QUEUE, GenerationStore
from website_service.validation import validator

ROOT = Path(__file__).resolve().parents[3]
QUEUE_URL = "website-generation"
DLQ_URL = "website-generation-dlq"


@pytest.fixture(scope="module")
def factory() -> Iterator[sessionmaker[Session]]:
    dsn = os.environ.get("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set TEST_DATABASE_URL to run the PostgreSQL generation intake tests")
    admin_url = psycopg_url(dsn)
    if "dbname" in admin_url.query:
        pytest.fail("Set the maintenance database in the URL path")
    name = f"proofolio_intake_{uuid4().hex}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as db:
            db.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE template0')
        url = admin_url.set(database=name)
        engine = create_engine(url)
        try:
            with admin.connect() as db:
                db.exec_driver_sql(f"""ALTER DATABASE "{name}" SET timezone TO 'Europe/Chisinau'""")
            with engine.connect() as db:
                assert db.scalar(text("SELECT current_database()")) == name
            subprocess.run(
                [sys.executable, "scripts/dev.py", "migrate"],
                cwd=ROOT,
                env={**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)},
                check=True,
            )
            yield sessionmaker(engine, expire_on_commit=False)
        finally:
            engine.dispose()
            with admin.connect() as db:
                db.exec_driver_sql(f'DROP DATABASE "{name}"')
    finally:
        admin.dispose()


@pytest.fixture
def profile_ready(factory: sessionmaker[Session]) -> ProfileReady:
    profile, job, user = uuid4(), uuid4(), uuid4()
    example = (ROOT / "contracts/examples/unified-profile.json").read_text(encoding="utf-8")
    with factory.begin() as db:
        db.execute(
            text("INSERT INTO core.users (id, email, name) VALUES (:user, :email, 'Test')"),
            {"user": user, "email": f"{user}@example.com"},
        )
        db.execute(
            text(
                "INSERT INTO core.jobs (id, user_id, template_id, status)"
                " VALUES (:job, :user, 'classic', 'GENERATING')"
            ),
            {"job": job, "user": user},
        )
        db.execute(
            text(
                "INSERT INTO core.profiles (id, job_id, user_id, profile_data)"
                " VALUES (:profile, :job, :user, CAST(:example AS jsonb))"
            ),
            {"profile": profile, "job": job, "user": user, "example": example},
        )
    return ProfileReady(
        schemaVersion=1,
        eventId=uuid4(),
        event="profile.ready",
        occurredAt=datetime.now(UTC),
        jobId=str(job),
        userId=str(user),
        profileId=str(profile),
        templateId="minimal",
    )


class FakeSqs:
    def __init__(self) -> None:
        self.changed = Condition()
        self.deleted: list[str] = []
        self.visibility: list[tuple[str, int]] = []
        self.sent: list[tuple[str, str]] = []
        self.send_error = False

    def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
        if self.send_error:
            raise RuntimeError("queue unavailable")
        self.sent.append((QueueUrl, MessageBody))

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:
        assert QueueUrl == QUEUE_URL
        self.deleted.append(ReceiptHandle)

    def change_message_visibility(
        self, *, QueueUrl: str, ReceiptHandle: str, VisibilityTimeout: int
    ) -> None:
        assert QueueUrl == QUEUE_URL
        with self.changed:
            self.visibility.append((ReceiptHandle, VisibilityTimeout))
            self.changed.notify_all()

    def wait_for_visibility(self, count: int) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: len(self.visibility) >= count, timeout=10)


def stub_draft(_profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
    return WebsiteDraft.model_validate(
        {
            "schemaVersion": 1,
            "templateId": manifest.id,
            "templateVersion": manifest.version,
            "content": {
                "sections": [{"id": "hero", "type": "HERO", "data": {"title": "Sample draft"}}],
            },
        }
    )


def fail_generation(_profile: UnifiedProfile, _manifest: TemplateManifest) -> WebsiteDraft:
    raise RuntimeError("private generator error")


def invalid_draft(profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
    draft = stub_draft(profile, manifest)
    # Bypass model validation to simulate an invalid return from an integration.
    section = draft.content.sections[0]
    return draft.model_copy(
        update={
            "content": draft.content.model_copy(
                update={
                    "sections": [
                        section.model_copy(
                            update={"data": HeroSectionData.model_construct(title="")}
                        )
                    ]
                }
            )
        }
    )


@dataclass
class Intake:
    sessions: sessionmaker[Session]
    ready: ProfileReady
    sqs: FakeSqs
    store: GenerationStore

    def deliver(
        self,
        handle: str = "original",
        generator: Generator = stub_draft,
        ready: ProfileReady | None = None,
    ) -> None:
        ProfileReadyConsumer(
            self.store, self.sqs, QUEUE_URL, DLQ_URL, latest_templates(), generator
        ).handle((ready or self.ready).model_dump_json(), handle, str(uuid4()))

    def websites(self) -> list[Website]:
        with self.sessions() as db:
            return list(
                db.scalars(select(Website).where(Website.profile_id == UUID(self.ready.profileId)))
            )

    def outbox(self) -> list[WebsiteOutbox]:
        with self.sessions() as db:
            return list(
                db.scalars(
                    select(WebsiteOutbox)
                    .where(WebsiteOutbox.payload["jobId"].as_string() == self.ready.jobId)
                    .order_by(WebsiteOutbox.created_at)
                )
            )

    def expire(self) -> None:
        self.update_website(
            generation_lease_expires_at=func.clock_timestamp() - timedelta(seconds=1)
        )

    def update_website(self, **values: object) -> None:
        with self.sessions.begin() as db:
            db.execute(
                update(Website)
                .where(Website.profile_id == UUID(self.ready.profileId))
                .values(**values)
            )


@pytest.fixture
def intake(factory: sessionmaker[Session], profile_ready: ProfileReady) -> Intake:
    return Intake(factory, profile_ready, FakeSqs(), GenerationStore(factory))


def test_five_parallel_deliveries_create_one_website_and_draft(intake: Intake) -> None:
    barrier = Barrier(5)
    release = Event()
    calls: list[str] = []

    def generate(profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
        calls.append(manifest.id)
        assert release.wait(10)
        return stub_draft(profile, manifest)

    def deliver(index: int) -> None:
        barrier.wait(10)
        intake.deliver(str(index), generate)

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(deliver, index) for index in range(5)]
        try:
            assert intake.sqs.wait_for_visibility(5)
            assert intake.sqs.deleted == []
        finally:
            release.set()
        for future in futures:
            future.result(timeout=10)

    (website,) = intake.websites()
    (result,) = intake.outbox()
    assert calls == ["minimal"]
    assert website.status == "PREVIEW_READY"
    assert website.draft_content == {
        "schemaVersion": 1,
        "content": {
            "sections": [{"id": "hero", "type": "HERO", "data": {"title": "Sample draft"}}]
        },
    }
    assert result.event_type == "website.generated"
    assert len(intake.sqs.deleted) == 1


def test_finished_duplicate_and_template_version(intake: Intake) -> None:
    intake.deliver()
    intake.deliver("duplicate", fail_generation)
    (website,) = intake.websites()
    assert website.status == "PREVIEW_READY"
    assert website.template_id == "minimal"  # The job row selects classic.
    assert website.template_version == latest_templates()["minimal"].version
    assert len(intake.outbox()) == 1
    assert intake.sqs.deleted == ["original", "duplicate"]


def test_active_lease_defers_and_expired_lease_is_reclaimed(intake: Intake) -> None:
    intake.store.claim(intake.ready)
    (website,) = intake.websites()
    intake.update_website(generation_lease_expires_at=func.clock_timestamp() + timedelta(minutes=3))
    intake.deliver("active", fail_generation)
    assert intake.sqs.deleted == []
    ((handle, timeout),) = intake.sqs.visibility
    assert handle == "active"
    assert 170 <= timeout <= 180
    assert intake.outbox() == []

    intake.expire()
    intake.deliver("expired")
    (reclaimed,) = intake.websites()
    assert reclaimed.id == website.id
    assert reclaimed.status == "PREVIEW_READY"
    assert intake.sqs.deleted == ["expired"]


def test_heartbeat_renews_lease_during_generation(
    intake: Intake, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(consumer, "RENEW_INTERVAL", 0.1)
    in_generation = Event()
    release = Event()

    def generate(profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
        in_generation.set()
        assert release.wait(10)
        return stub_draft(profile, manifest)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(intake.deliver, "heartbeat", generate)
        try:
            assert in_generation.wait(10)
            (before,) = intake.websites()
            with intake.sqs.changed:
                count = len(intake.sqs.visibility) + 2
            assert intake.sqs.wait_for_visibility(count)
            (after,) = intake.websites()
            assert before.generation_lease_expires_at is not None
            assert after.generation_lease_expires_at is not None
            assert after.generation_lease_expires_at > before.generation_lease_expires_at
            assert ("heartbeat", 900) in intake.sqs.visibility
        finally:
            release.set()
        future.result(timeout=10)
    assert intake.sqs.deleted == ["heartbeat"]


def test_stale_worker_cannot_write_while_the_new_lease_is_active(intake: Intake) -> None:
    old_started, new_started = Event(), Event()
    release_old, release_new = Event(), Event()

    def old_generator(profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
        old_started.set()
        assert release_old.wait(10)
        return stub_draft(profile, manifest)

    def new_generator(profile: UnifiedProfile, manifest: TemplateManifest) -> WebsiteDraft:
        new_started.set()
        assert release_new.wait(10)
        return stub_draft(profile, manifest)

    with ThreadPoolExecutor(max_workers=2) as pool:
        old = pool.submit(intake.deliver, "old", old_generator)
        try:
            assert old_started.wait(10)
            intake.expire()
            new = pool.submit(intake.deliver, "new", new_generator)
            assert new_started.wait(10)
            release_old.set()
            old.result(timeout=10)
            (website,) = intake.websites()
            assert website.status == "GENERATING"
            assert website.draft_content is None
            assert intake.outbox() == []
            assert intake.sqs.deleted == []
        finally:
            release_old.set()
            release_new.set()
        new.result(timeout=10)
    (website,) = intake.websites()
    assert website.status == "PREVIEW_READY"
    assert intake.sqs.deleted == ["new"]


def test_failed_generation_retry_reuses_same_row(intake: Intake) -> None:
    intake.deliver(generator=fail_generation)
    (failed,) = intake.websites()
    assert failed.status == "GENERATION_FAILED"
    intake.deliver("stale-duplicate")
    assert len(intake.outbox()) == 1

    assert intake.store.reset_failed(failed.id, failed.user_id) is None
    (reserved,) = intake.websites()
    assert reserved.generation_lease_expires_at is not None
    assert reserved.generation_lease_expires_at > datetime.now(UTC)
    intake.deliver("stale-after-reset")
    assert len(intake.outbox()) == 1
    intake.deliver(
        "retry",
        ready=intake.ready.model_copy(
            update={
                "eventId": uuid4(),
                "occurredAt": reserved.updated_at.astimezone(UTC) + timedelta(microseconds=1),
            }
        ),
    )
    (website,) = intake.websites()
    assert website.id == failed.id
    assert website.status == "PREVIEW_READY"
    assert website.error_code is None
    assert [row.event_type for row in intake.outbox()] == ["website.failed", "website.generated"]


def test_invalid_draft_is_rejected(intake: Intake) -> None:
    intake.deliver(generator=invalid_draft)
    (website,) = intake.websites()
    (failure,) = intake.outbox()
    assert website.status == "GENERATION_FAILED"
    assert website.draft_content is None
    assert website.error_code == "AI_OUTPUT_INVALID"
    assert failure.payload["errorCode"] == "AI_OUTPUT_INVALID"
    assert failure.payload["stage"] == "WEBSITE_GENERATION"


@pytest.mark.parametrize("field", ["userId", "jobId"])
def test_mismatched_profile_is_sent_to_dlq_before_ack(intake: Intake, field: str) -> None:
    rejected = intake.ready.model_copy(update={field: str(uuid4())})
    intake.sqs.send_error = True
    with pytest.raises(RuntimeError, match="queue unavailable"):
        intake.deliver(ready=rejected)
    assert intake.sqs.deleted == []
    intake.sqs.send_error = False
    intake.deliver(ready=rejected)
    assert intake.sqs.sent == [(DLQ_URL, rejected.model_dump_json())]
    assert intake.sqs.deleted == ["original"]
    assert intake.websites() == []
    assert intake.outbox() == []


def test_malformed_contract_is_left_to_sqs_redrive(intake: Intake) -> None:
    inbox = ProfileReadyConsumer(
        intake.store, intake.sqs, QUEUE_URL, DLQ_URL, latest_templates(), stub_draft
    )
    body = intake.ready.model_dump(mode="json")
    body["occurredAt"] = "2026-01-03T11:00:00+02:00"
    inbox.handle(json.dumps(body), "invalid", "message")
    assert intake.sqs.deleted == []
    assert intake.sqs.sent == []
    assert intake.websites() == []


@pytest.mark.parametrize(
    ("generator", "event_type"),
    [(stub_draft, "website.generated"), (fail_generation, "website.failed")],
)
def test_relay_recovers_committed_result(
    intake: Intake, generator: Generator, event_type: str
) -> None:
    intake.deliver(generator=generator)
    (pending,) = intake.outbox()
    assert pending.sent_at is None
    assert intake.sqs.deleted == ["original"]

    intake.sqs.send_error = True
    relay = OutboxRelay(intake.sessions, WebsiteOutbox, {RESULTS_QUEUE: "results"}, intake.sqs)
    while relay.run_once():
        pass
    assert intake.outbox()[0].sent_at is None
    intake.sqs.send_error = False
    restarted = OutboxRelay(intake.sessions, WebsiteOutbox, {RESULTS_QUEUE: "results"}, intake.sqs)
    while restarted.run_once():
        pass

    (result,) = intake.outbox()
    assert result.sent_at is not None
    assert result.event_type == event_type
    (payload,) = [
        payload
        for queue, body in intake.sqs.sent
        if queue == "results" and (payload := json.loads(body))["jobId"] == intake.ready.jobId
    ]
    validator(f"events/{event_type}").validate(payload)
    assert payload == pending.payload
    if event_type == "website.failed":
        assert payload["errorMessage"] == "Website generation failed. Please try again."
        assert payload["attempts"] == 1


@pytest.mark.parametrize("generator", [stub_draft, fail_generation])
def test_outcome_and_outbox_roll_back_together(intake: Intake, generator: Generator) -> None:
    def abort_after_flush(db: Session) -> None:
        if any(isinstance(row, WebsiteOutbox) for row in db.new):
            db.flush()
            raise RuntimeError("simulated commit failure")

    event.listen(intake.sessions, "before_commit", abort_after_flush)
    try:
        with pytest.raises(RuntimeError, match="simulated commit failure"):
            intake.deliver(generator=generator)
    finally:
        event.remove(intake.sessions, "before_commit", abort_after_flush)

    (website,) = intake.websites()
    assert website.status == "GENERATING"
    assert website.draft_content is None
    assert website.error_code is None
    assert website.generation_lease_expires_at is not None
    assert intake.outbox() == []
    assert intake.sqs.deleted == []
