"""Verify retry and interruption recovery against migrated PostgreSQL."""

import json
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from threading import Barrier
from typing import Any, cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from proofolio_contracts.models import ErrorCode, ProfileReady
from proofolio_http_auth import sign_request
from proofolio_outbox import OutboxRelay
from pydantic import JsonValue
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker
from test_migrations import dev_migration, fresh_database
from test_publish_db import DRAFT, ROOT, SECRET, Actor, Site, new_actor, new_site
from test_publish_db import internal as internal
from website_service.db_models import Website, WebsiteOutbox
from website_service.generation import Claim, GeneratedDraft, GenerationStore, Lease

from core_backend import aggregation, preview
from core_backend.aggregation import PROFILE_READY_QUEUE, ProfileAggregator
from core_backend.config import Settings
from core_backend.db_models import CoreOutbox, ExtractionResult, Job, JobTask, Profile
from core_backend.ingestion import IngestedSources
from core_backend.main import create_app
from core_backend.orchestration import _schema_validator, create_job
from core_backend.results import Outcome, ProcessingResultsHandler
from core_backend.retry import GENERATION_RETRY_QUEUE, prepare_generation_retry


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    with fresh_database() as (url, engine):
        dev_migration(url, "migrate")
        yield sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            monkeypatch.setenv(*line.split("=", 1))
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", SECRET)
    return Settings()


def public_client(
    factory: sessionmaker[Session], settings: Settings, actor: Actor
) -> TestClient:
    app = create_app(settings)
    app.state.session_factory = factory
    return TestClient(
        app,
        base_url="https://localhost",
        headers={"X-CSRF-Token": actor.csrf},
        cookies={"pf_session": actor.cookie},
        raise_server_exceptions=False,
    )


def example(name: str, **fields: Any) -> dict[str, Any]:
    path = ROOT / "contracts" / "examples" / f"{name}.json"
    payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return {**payload, **fields}


class ResultFiles(dict[str, bytes]):
    def read(self, key: str) -> bytes:
        return self[key]


def requests(db: Session, job_id: UUID) -> list[CoreOutbox]:
    return list(
        db.scalars(
            select(CoreOutbox)
            .where(CoreOutbox.payload["jobId"].as_string() == str(job_id))
            .order_by(CoreOutbox.created_at, CoreOutbox.id)
        )
    )


def source_job(
    factory: sessionmaker[Session], actor: Actor
) -> tuple[UUID, dict[str, str]]:
    job_id = uuid4()
    response = create_job(
        IngestedSources(actor.id, job_id, "minimal", "input/cv.pdf", "octocat", None),
        factory,
    )
    with factory.begin() as db:
        db.get_one(Job, job_id).status = "PROCESSING"
        for row in requests(db, job_id):
            row.sent_at = datetime.now(UTC)
    return job_id, {task.sourceType: task.taskId for task in response.tasks}


def source_failure(actor: Actor, job_id: UUID, task_id: str, source: str = "CV") -> str:
    return json.dumps(
        example(
            "processing.failed",
            eventId=str(uuid4()),
            userId=str(actor.id),
            jobId=str(job_id),
            taskId=task_id,
            sourceType=source,
            stage="CV_EXTRACTION" if source == "CV" else "GITHUB_ANALYSIS",
            errorCode="AI_PROVIDER_UNAVAILABLE",
            retryable=True,
            attempt=1,
        )
    )


def completion(
    files: ResultFiles, job_id: UUID, task_id: str, source: str, attempt: int
) -> str:
    key = f"{job_id}/{task_id}/{attempt}/{source.lower()}.json"
    files[key] = json.dumps(
        example(f"{source.lower()}-result", jobId=str(job_id), taskId=task_id)
    ).encode()
    return json.dumps(
        example(
            "processing.completed",
            eventId=str(uuid4()),
            jobId=str(job_id),
            taskId=task_id,
            sourceType=source,
            attempt=attempt,
            resultS3Key=key,
        )
    )


def test_optional_completion_is_retained_and_retry_aggregates(
    factory: sessionmaker[Session], settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The installed (non-editable) services cannot find contracts/ by walking up.
    monkeypatch.setenv("CONTRACTS_DIR", str(ROOT / "contracts"))
    actor = new_actor(factory)
    job_id, tasks = source_job(factory, actor)
    files = ResultFiles()
    handler = ProcessingResultsHandler(
        factory, files, ProfileAggregator(factory, files)
    )
    cv_failure = source_failure(actor, job_id, tasks["CV"])
    assert handler.handle(cv_failure) == Outcome.APPLIED
    optional = completion(files, job_id, tasks["GITHUB"], "GITHUB", 1)
    assert handler.handle(optional) == Outcome.APPLIED
    assert handler.handle(optional) == Outcome.IGNORED
    with factory() as db:
        job = db.get_one(Job, job_id)
        assert (job.status, job.failed_stage, job.failed_retryable) == (
            "FAILED",
            "CV_EXTRACTION",
            True,
        )
        assert job.error_code == "AI_PROVIDER_UNAVAILABLE"
        assert db.scalar(select(Profile.id).where(Profile.job_id == job_id)) is None
        github_id = UUID(tasks["GITHUB"])
        optional_result = db.scalar(
            select(ExtractionResult.id).where(ExtractionResult.job_task_id == github_id)
        )
        assert optional_result is not None

    client = public_client(factory, settings, actor)
    path = f"/api/jobs/{job_id}"
    first = client.post(f"{path}/retry")
    assert first.status_code == 202
    _schema_validator("http", "job-status-response").validate(first.json())
    assert client.get(path).json() == first.json()
    assert client.post(f"{path}/retry").status_code == 409
    with factory() as db:
        (new,) = [row for row in requests(db, job_id) if row.sent_at is None]
        assert new.payload["taskId"] == tasks["CV"]
        assert new.payload["attempt"] == 2 and new.payload["cvS3Key"] == "input/cv.pdf"
        assert db.get_one(JobTask, github_id).attempt == 1

    old_completion = completion(files, job_id, tasks["CV"], "CV", 1)
    assert handler.handle(old_completion) == Outcome.IGNORED
    assert handler.handle(cv_failure) == Outcome.IGNORED
    assert client.get(path).json() == first.json()
    current = completion(files, job_id, tasks["CV"], "CV", 2)
    fast_host_time = datetime.now(UTC) + timedelta(days=1)

    class FastHostClock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime: # type: ignore[override]
            return fast_host_time.astimezone(tz)

    with monkeypatch.context() as patch:
        patch.setattr(aggregation, "datetime", FastHostClock)
        assert handler.handle(current) == Outcome.APPLIED
    assert handler.handle(current) == Outcome.IGNORED
    assert client.get(path).json()["status"] == "GENERATING"
    with factory() as db:
        assert db.get_one(ExtractionResult, optional_result).job_task_id == github_id
        rows = requests(db, job_id)
        assert len(rows) == 4  # Initial requests, retry, profile.ready.
        (ready,) = [
            ProfileReady.model_validate(row.payload)
            for row in rows
            if row.event_type == "profile.ready"
        ]

    store = GenerationStore(factory)
    claim = store.claim(ready)
    assert isinstance(claim, Claim)
    assert store.finish(claim.lease, ready, ErrorCode.AI_OUTPUT_INVALID)
    assert store.reset_failed(claim.lease.website_id, actor.id) is None
    # The fast Core host cannot make its old delivery eligible again.
    assert store.claim(ready) is None


def test_retry_rolls_back_and_concurrent_requests_enqueue_each_failed_task_once(
    factory: sessionmaker[Session], settings: Settings
) -> None:
    actor = new_actor(factory)
    job_id, tasks = source_job(factory, actor)
    handler = ProcessingResultsHandler(factory, ResultFiles())
    assert handler.handle(source_failure(actor, job_id, tasks["CV"])) == Outcome.APPLIED
    optional = source_failure(actor, job_id, tasks["GITHUB"], "GITHUB")
    assert handler.handle(optional) == Outcome.APPLIED
    assert handler.handle(optional) == Outcome.IGNORED
    client = public_client(factory, settings, actor)
    path = f"/api/jobs/{job_id}/retry"

    def fail_insert(_mapper: Any, _connection: Any, row: CoreOutbox) -> None:
        if row.payload["attempt"] == 2:
            raise RuntimeError("outbox insert failed")

    event.listen(CoreOutbox, "before_insert", fail_insert)
    try:
        assert client.post(path).status_code == 500
    finally:
        event.remove(CoreOutbox, "before_insert", fail_insert)

    with factory() as db:
        assert db.get_one(Job, job_id).status == "FAILED"
        assert len(requests(db, job_id)) == 2
        for task_id in tasks.values():
            task = db.get_one(JobTask, UUID(task_id))
            assert (task.status, task.attempt) == ("FAILED", 1)

    start = Barrier(2)

    def retry() -> int:
        start.wait(timeout=10)
        return public_client(factory, settings, actor).post(path).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [pool.submit(retry) for _ in range(2)]
        assert sorted(result.result(timeout=15) for result in responses) == [202, 409]
    with factory() as db:
        pending = [row.payload for row in requests(db, job_id) if row.sent_at is None]
        assert {row["taskId"] for row in pending} == set(tasks.values())
        assert len(pending) == 2 and all(row["attempt"] == 2 for row in pending)
        assert db.get_one(Job, job_id).warnings == []


def sign_reset(
    client: TestClient, site: Site, credentials: str
) -> tuple[int, dict[str, Any]]:
    target = f"/internal/websites/{site.id}/retry-generation"
    ts = str(int(time.time()) - (120 if credentials == "expired" else 0))
    actor = str(site.actor.id if credentials != "other-owner" else uuid4())
    signature = sign_request(SECRET, "POST", target, ts, b"", actor)
    headers = {"X-Actor-User-Id": actor, "X-Service-Timestamp": ts}
    if credentials != "missing":
        headers["X-Service-Signature"] = (
            signature if credentials != "invalid" else "invalid"
        )
    response = client.post(target, headers=headers)
    payload: dict[str, Any] = response.json()
    return response.status_code, payload


def test_internal_reset_validates_credentials_and_state(
    internal: TestClient, factory: sessionmaker[Session]
) -> None:
    site = new_site(factory, status="PREVIEW_READY")
    for credentials in ("missing", "invalid", "expired"):
        status, payload = sign_reset(internal, site, credentials)
        assert status == 401
        assert payload["error"]["code"] == "UNAUTHENTICATED"
    status, payload = sign_reset(internal, site, "other-owner")
    assert status == 404
    assert payload["error"]["code"] == "NOT_FOUND"
    status, payload = sign_reset(internal, site, "valid")
    assert status == 409
    assert payload["error"]["code"] == "JOB_NOT_RETRYABLE"


def generation_failure(
    factory: sessionmaker[Session], actor: Actor | None = None
) -> tuple[Site, UUID, UUID]:
    # This fixture represents the durable outcome that BE-19 will set on Core.
    site = new_site(factory, actor, status="GENERATION_FAILED", job_status="FAILED")
    task_id = uuid4()
    with factory.begin() as db:
        job = db.get_one(Job, site.job_id)
        job.template_id = "minimal"
        job.failed_stage = "WEBSITE_GENERATION"
        job.error_code = "AI_OUTPUT_INVALID"
        job.error_message = "Generation failed."
        job.failed_retryable = True
        job.failed_at = datetime.now(UTC)
        website = db.get_one(Website, site.id)
        website.template_id = job.template_id
        website.error_code, website.error_message = job.error_code, job.error_message
        db.add(
            JobTask(
                id=task_id,
                job_id=job.id,
                source_type="CV",
                status="COMPLETED",
                attempt=1,
            )
        )
        db.flush()
        db.add(
            ExtractionResult(
                job_task_id=task_id, source_type="CV", result_s3_key="cv.json"
            )
        )
        return site, website.profile_id, task_id


def test_generation_retry_recovers_lost_response_and_preserves_the_generation(
    factory: sessionmaker[Session],
    settings: Settings,
    internal: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site, profile_id, task_id = generation_failure(factory)
    client = public_client(factory, settings, site.actor)
    path = f"/api/jobs/{site.job_id}"
    other_site, _, _ = generation_failure(factory, site.actor)
    with factory.begin() as db:
        db.get_one(Job, site.job_id).website_id = other_site.id
    assert client.post(f"{path}/retry").status_code == 409
    with factory.begin() as db:
        job = db.get_one(Job, site.job_id)
        assert job.status == "FAILED" and requests(db, site.job_id) == []
        job.website_id = site.id

    accepted = client.post(f"{path}/retry")
    assert accepted.status_code == 202
    assert accepted.json()["status"] == "GENERATING"
    assert accepted.json()["websiteId"] == str(site.id)
    assert client.post(f"{path}/retry").status_code == 409

    statuses: list[int] = []

    def forward(request: httpx.Request) -> httpx.Response:
        response = internal.post(
            str(request.url),
            headers=request.headers.multi_items(),
            content=request.content,
        )
        statuses.append(response.status_code)
        if len(statuses) == 1:
            assert response.content == b""
            raise httpx.ReadTimeout(
                "Lost the response after the Website reset committed."
            )
        return httpx.Response(
            response.status_code,
            headers=response.headers.multi_items(),
            content=response.content,
        )

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(forward)),
    )
    sent: list[str] = []
    send_attempts = 0

    class Queue:
        def send_message(self, *, QueueUrl: str, MessageBody: str) -> None:
            nonlocal send_attempts
            assert QueueUrl == PROFILE_READY_QUEUE
            send_attempts += 1
            if send_attempts == 1:
                raise RuntimeError("The queue was temporarily unavailable.")
            sent.append(MessageBody)

    def relay() -> OutboxRelay:
        return OutboxRelay(
            factory,
            CoreOutbox,
            {PROFILE_READY_QUEUE: PROFILE_READY_QUEUE},
            Queue(),
            before_send=partial(prepare_generation_retry, settings=settings),
        )

    assert relay().run_once()  # Website commits, but Core still holds a reset intent.
    assert sent == []
    with factory() as db:
        website = db.get_one(Website, site.id)
        assert website.status == "GENERATING"
        assert website.error_code is None and website.error_message is None
        expiry = website.generation_lease_expires_at
        assert expiry is not None and expiry > datetime.now(UTC)
        (pending,) = requests(db, site.job_id)
        assert pending.queue == GENERATION_RETRY_QUEUE and pending.sent_at is None
        old = ProfileReady.model_validate(
            {**pending.payload, "occurredAt": website.updated_at - timedelta(seconds=1)}
        )
    store = GenerationStore(factory)
    assert (
        store.claim(old) is None
    )  # An earlier delivery cannot consume this reservation.
    assert store.renew(Lease(site.id, expiry)) is None  # The reservation has no worker.
    assert (
        relay().run_once()
    )  # Replays the reset, acknowledges the 409 and commits the send phase.
    assert statuses == [200, 409] and sent == []
    assert relay().run_once()
    assert statuses == [200, 409] and sent == []
    with factory() as db:
        (pending,) = requests(db, site.job_id)
        assert pending.queue == PROFILE_READY_QUEUE and pending.sent_at is None
    assert relay().run_once()  # Delivery recovery needs no further Website reset.
    assert not relay().run_once() and statuses == [200, 409]
    (message,) = sent
    ready = ProfileReady.model_validate_json(message)
    assert (ready.profileId, ready.templateId) == (str(profile_id), "minimal")
    assert "attempt" not in json.loads(message)
    claim = store.claim(ready)
    assert isinstance(claim, Claim) and claim.lease.website_id == site.id
    assert (
        claim.lease.expires_at > expiry
    )  # The fresh reservation was immediately claimable.
    assert isinstance(
        store.claim(ready), int
    )  # No second worker during an active lease.
    draft = GeneratedDraft("1.0.0", cast(dict[str, JsonValue], DRAFT))
    assert store.finish(claim.lease, ready, draft)
    assert store.claim(ready) is None
    with factory() as db:
        assert db.get_one(Website, site.id).profile_id == profile_id
        task = db.get_one(JobTask, task_id)
        assert (task.status, task.attempt) == ("COMPLETED", 1)
        assert db.scalar(
            select(ExtractionResult.id).where(ExtractionResult.job_task_id == task_id)
        )
        payload = db.scalars(select(WebsiteOutbox.payload)).one()
    handler = ProcessingResultsHandler(factory, ResultFiles())
    assert handler.handle(json.dumps(payload)) == Outcome.APPLIED
    assert handler.handle(json.dumps(payload)) == Outcome.IGNORED
    assert client.get(path).json()["status"] == "PREVIEW_READY"
