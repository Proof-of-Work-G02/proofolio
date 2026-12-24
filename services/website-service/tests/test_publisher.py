"""Website publisher (BE-21): render worker clients, uploads and the publish flow.

The flow tests run on PostgreSQL (``TEST_DATABASE_URL``) and reserve the slug through
the real BE-20 publish transaction. ``RENDER_WORKER_URL`` adds the golden test
against the real render worker container. ``HOSTING_TEST_URL`` also checks the
published output through the local hosting proxy and private RustFS bucket.
"""

import base64
import io
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import boto3
import httpx
import pytest
from botocore.config import Config
from botocore.exceptions import ReadTimeoutError
from proofolio_contracts.models import ErrorCode
from proofolio_http_auth import verify_request
from pydantic import JsonValue
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker
from test_generation_intake import factory as factory  # PostgreSQL with migrations

from website_service.db_models import Website, WebsiteOutbox
from website_service.publish import PUBLISH_EVENT, _publish
from website_service.publisher import (
    HttpRenderWorker,
    LambdaRenderWorker,
    PublishConsumer,
    PublishFailed,
    Rendered,
    RenderedFile,
    S3SiteStorage,
    parse_render_response,
    upload_order,
)
from website_service.validation import validator

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "services/render-worker/tests/__golden__/classic/1.0.0/full/index.html"
SECRET = "publisher-test-secret"
VERSIONS = ("0.1.0",)
HTML = b"<!doctype html><html><head><title>Alex</title></head><body><h1>Alex</h1></body></html>"
CSS = b"body{margin:0}"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def render_body(
    files: list[tuple[str, str, bytes]] | None = None, version: str = "0.1.0"
) -> dict[str, Any]:
    files = files or [
        ("assets/style.css", "text/css; charset=utf-8", CSS),
        ("index.html", "text/html; charset=utf-8", HTML),
    ]
    return {
        "files": [{"path": p, "contentType": t, "contentBase64": b64(d)} for p, t, d in files],
        "rendererVersion": version,
    }


def no_sleep(_seconds: float) -> None:
    pass


# -- HTTP render worker ---------------------------------------------------------------


def http_worker(
    handler: Callable[[httpx.Request], httpx.Response], calls: list[httpx.Request]
) -> HttpRenderWorker:
    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record))
    return HttpRenderWorker("http://worker", SECRET, VERSIONS, client, sleep=no_sleep)


def ok(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=render_body(), headers={"X-Renderer-Version": "0.1.0"})


def test_http_worker_signs_the_request_and_decodes_files() -> None:
    calls: list[httpx.Request] = []

    rendered = http_worker(ok, calls).render({"templateId": "classic"})

    [request] = calls
    assert request.url.path == "/render"
    assert verify_request(
        SECRET,
        "POST",
        "/render",
        request.headers["X-Service-Timestamp"],
        request.content,
        request.headers["X-Service-Signature"],
    )
    assert rendered.renderer_version == "0.1.0"
    assert [(f.path, f.body) for f in rendered.files] == [
        ("assets/style.css", CSS),
        ("index.html", HTML),
    ]


@pytest.mark.parametrize("status", [422, 404, 401, 413])
def test_http_worker_does_not_retry_client_errors(status: int) -> None:
    calls: list[httpx.Request] = []
    error = {"error": {"code": "VALIDATION_ERROR", "message": "Invalid", "requestId": "r"}}
    worker = http_worker(lambda _r: httpx.Response(status, json=error), calls)

    with pytest.raises(PublishFailed) as failure:
        worker.render({})

    assert failure.value.code == ErrorCode.PUBLISH_ASSET_ERROR
    assert len(calls) == 1


def test_http_worker_retries_5xx_three_times() -> None:
    calls: list[httpx.Request] = []
    worker = http_worker(lambda _r: httpx.Response(503), calls)

    with pytest.raises(PublishFailed) as failure:
        worker.render({})

    assert failure.value.code == ErrorCode.RETRIES_EXHAUSTED
    assert len(calls) == 4  # the call plus 3 retries


def test_http_worker_reports_timeouts() -> None:
    calls: list[httpx.Request] = []

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(PublishFailed) as failure:
        http_worker(slow, calls).render({})

    assert failure.value.code == ErrorCode.TIMEOUT
    assert len(calls) == 4


def test_http_worker_recovers_after_a_retry() -> None:
    calls: list[httpx.Request] = []
    answers = iter([httpx.Response(500), ok(httpx.Request("POST", "http://worker"))])

    rendered = http_worker(lambda _r: next(answers), calls).render({})

    assert len(calls) == 2 and rendered.files[-1].path == "index.html"


def test_http_worker_rejects_renderer_versions_not_allowed() -> None:
    def other_version(_r: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=render_body(version="9.0.0"), headers={"X-Renderer-Version": "9.0.0"}
        )

    with pytest.raises(PublishFailed, match="not allowed"):
        http_worker(other_version, []).render({})


def test_payloads_over_six_megabytes_are_rejected() -> None:
    calls: list[httpx.Request] = []
    huge: dict[str, JsonValue] = {"draft": "x" * (6 * 1024 * 1024)}

    with pytest.raises(PublishFailed, match="over 6 MB"):
        http_worker(ok, calls).render(huge)
    assert calls == []

    big = httpx.Response(200, content=b" " * (6 * 1024 * 1024 + 1))
    with pytest.raises(PublishFailed, match="over 6 MB"):
        http_worker(lambda _r: big, []).render({})


# -- Lambda render worker ---------------------------------------------------------------


class FakeLambda:
    def __init__(self, answers: list[Any]) -> None:
        self.answers = answers
        self.calls: list[dict[str, Any]] = []

    def invoke(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        result: dict[str, Any] = {"Payload": io.BytesIO(json.dumps(answer[0]).encode())}
        if answer[1]:
            result["FunctionError"] = answer[1]
        return result


def test_lambda_worker_invokes_the_function() -> None:
    fake = FakeLambda([(render_body(), None)])

    rendered = LambdaRenderWorker(fake, "render-worker", VERSIONS, sleep=no_sleep).render(
        {"templateId": "classic"}
    )

    assert rendered.files[-1].body == HTML
    [call] = fake.calls
    assert call["FunctionName"] == "render-worker"
    assert call["InvocationType"] == "RequestResponse"
    assert json.loads(call["Payload"]) == {"templateId": "classic"}


def test_lambda_validation_error_is_not_retried() -> None:
    error = {"error": {"code": "VALIDATION_ERROR", "message": "Invalid", "requestId": "r"}}
    fake = FakeLambda([(error, None)])

    with pytest.raises(PublishFailed) as failure:
        LambdaRenderWorker(fake, "f", VERSIONS, sleep=no_sleep).render({})

    assert failure.value.code == ErrorCode.PUBLISH_ASSET_ERROR
    assert len(fake.calls) == 1


def test_lambda_crashes_and_timeouts_are_retried() -> None:
    crash = ({"errorMessage": "boom"}, "Unhandled")
    timeout = ReadTimeoutError(endpoint_url="https://lambda")
    fake = FakeLambda([crash, timeout, (render_body(), None)])

    rendered = LambdaRenderWorker(fake, "f", VERSIONS, sleep=no_sleep).render({})

    assert len(fake.calls) == 3 and rendered.renderer_version == "0.1.0"


# -- response checks and upload order ----------------------------------------------------


@pytest.mark.parametrize(
    "files",
    [
        [("index.html", "text/html", b"<html><script>alert(1)</script></html>")],
        [("app.js", "text/javascript", b"alert(1)"), ("index.html", "text/html", HTML)],
        [("index.html", "text/plain", HTML)],
        [("assets/style.css", "text/css", CSS)],  # no index.html
    ],
)
def test_responses_with_scripts_wrong_types_or_no_index_are_rejected(
    files: list[tuple[str, str, bytes]],
) -> None:
    with pytest.raises(PublishFailed):
        parse_render_response(render_body(files), "0.1.0", VERSIONS)


def test_index_html_is_uploaded_last() -> None:
    files = [
        RenderedFile("index.html", "text/html", HTML),
        RenderedFile("assets/style.css", "text/css", CSS),
        RenderedFile("assets/photo.webp", "image/webp", b"img"),
    ]

    assert [f.path for f in upload_order(files)] == [
        "assets/style.css",
        "assets/photo.webp",
        "index.html",
    ]


# -- publish flow (PostgreSQL) --------------------------------------------------------


class FakeWorker:
    def __init__(self, *answers: Rendered | PublishFailed) -> None:
        self.answers = list(answers)
        self.requests: list[dict[str, Any]] = []

    def render(self, request: dict[str, Any]) -> Rendered:
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, PublishFailed):
            raise answer
        return answer


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[str, bytes]] = {}
        self.order: list[str] = []

    def upload(self, slug: str, files: Any) -> None:
        for file in upload_order(files):
            key = f"{slug}/{file.path}"
            self.objects[key] = (file.content_type, file.body)
            self.order.append(key)

    def delete(self, slug: str) -> None:
        for key in [k for k in self.objects if k.startswith(f"{slug}/")]:
            del self.objects[key]


RENDERED = parse_render_response(render_body(), "0.1.0", VERSIONS)
DRAFT = json.loads((ROOT / "contracts/examples/website-draft.json").read_text(encoding="utf-8"))


def ready_website(factory: sessionmaker[Session]) -> tuple[UUID, UUID, UUID]:
    """A user, a PREVIEW_READY job and website; returns (user, job, website)."""
    user, job, profile, website = uuid4(), uuid4(), uuid4(), uuid4()
    with factory.begin() as db:
        db.execute(
            text("INSERT INTO core.users (id, email, name) VALUES (:u, :e, 'Test')"),
            {"u": user, "e": f"{user}@example.com"},
        )
        db.execute(
            text(
                "INSERT INTO core.jobs (id, user_id, template_id, status, website_id)"
                " VALUES (:j, :u, 'classic', 'PREVIEW_READY', :w)"
            ),
            {"j": job, "u": user, "w": website},
        )
        db.execute(
            text(
                "INSERT INTO core.profiles (id, job_id, user_id, profile_data)"
                " VALUES (:p, :j, :u, '{}'::jsonb)"
            ),
            {"p": profile, "j": job, "u": user},
        )
        db.add(
            Website(
                id=website,
                user_id=user,
                profile_id=profile,
                template_id="classic",
                template_version="1.0.0",
                status="PREVIEW_READY",
                draft_content={"schemaVersion": 1, "content": DRAFT["content"]},
            )
        )
    return user, job, website


def request_publish(factory: sessionmaker[Session], user: UUID, website: UUID, slug: str) -> str:
    """BE-20: reserve the slug; returns the website.publish.requested body."""
    status, _ = _publish(factory, website, user, slug)
    assert status == 202
    with factory() as db:
        row = db.scalars(
            select(WebsiteOutbox)
            .where(WebsiteOutbox.event_type == PUBLISH_EVENT)
            .where(WebsiteOutbox.payload["websiteId"].as_string() == str(website))
            .order_by(WebsiteOutbox.created_at.desc())
        ).first()
    assert row is not None
    return json.dumps(row.payload)


def results(factory: sessionmaker[Session], website: UUID) -> list[dict[str, Any]]:
    with factory() as db:
        rows = db.scalars(
            select(WebsiteOutbox)
            .where(WebsiteOutbox.queue == "processing-results")
            .where(WebsiteOutbox.payload["websiteId"].as_string() == str(website))
            .order_by(WebsiteOutbox.created_at)
        ).all()
    return [row.payload for row in rows]


def website_row(factory: sessionmaker[Session], website: UUID) -> Website:
    with factory() as db:
        row = db.get(Website, website)
    assert row is not None
    return row


def consumer(factory: sessionmaker[Session], worker: Any, storage: FakeStorage) -> PublishConsumer:
    return PublishConsumer(factory, None, "website-publishing", worker, storage, "localhost")


def slug() -> str:
    return f"site-{uuid4().hex[:12]}"


def test_publish_uploads_files_and_reports_published(factory: sessionmaker[Session]) -> None:
    user, job, website = ready_website(factory)
    name = slug()
    body = request_publish(factory, user, website, name)
    worker, storage = FakeWorker(RENDERED), FakeStorage()

    assert consumer(factory, worker, storage).handle(body, 1, "m1") is True

    # The stored draft and template version go to the worker, re-validated.
    [request] = worker.requests
    validator("http/render-request").validate(request)
    assert (request["templateId"], request["templateVersion"]) == ("classic", "1.0.0")
    assert request["draft"]["content"] == DRAFT["content"]
    # Every file under the slug, index.html last, with its content type.
    assert storage.order == [f"{name}/assets/style.css", f"{name}/index.html"]
    assert storage.objects[f"{name}/index.html"] == ("text/html; charset=utf-8", HTML)
    assert storage.objects[f"{name}/assets/style.css"][0] == "text/css; charset=utf-8"
    row = website_row(factory, website)
    assert (row.status, row.s3_path, row.published_url) == (
        "PUBLISHED",
        f"{name}/",
        f"https://{name}.localhost",
    )
    [event] = results(factory, website)
    validator("events/website.published").validate(event)
    assert (event["jobId"], event["userId"], event["slug"], event["url"]) == (
        str(job),
        str(user),
        name,
        f"https://{name}.localhost",
    )


def test_failure_after_slug_reservation_then_retry_succeeds(
    factory: sessionmaker[Session],
) -> None:
    user, job, website = ready_website(factory)
    name = slug()
    first = request_publish(factory, user, website, name)
    broken = PublishFailed(ErrorCode.RETRIES_EXHAUSTED, "render worker down")
    worker, storage = FakeWorker(broken, RENDERED), FakeStorage()

    assert consumer(factory, worker, storage).handle(first, 2, "m1") is True

    row = website_row(factory, website)
    assert (row.status, row.slug, row.error_code) == ("PUBLISH_FAILED", name, "RETRIES_EXHAUSTED")
    [failed] = results(factory, website)
    validator("events/website.failed").validate(failed)
    assert (failed["stage"], failed["errorCode"], failed["retryable"], failed["attempts"]) == (
        "WEBSITE_PUBLISHING",
        "RETRIES_EXHAUSTED",
        True,
        2,
    )
    assert storage.objects == {}

    # Core returns the job to PREVIEW_READY (BE-19); the user retries the same slug.
    with factory.begin() as db:
        db.execute(text("UPDATE core.jobs SET status = 'PREVIEW_READY' WHERE id = :j"), {"j": job})
    retry = request_publish(factory, user, website, name)
    assert consumer(factory, worker, storage).handle(retry, 1, "m2") is True

    row = website_row(factory, website)
    assert (row.status, row.error_code, row.published_url) == (
        "PUBLISHED",
        None,
        f"https://{name}.localhost",
    )
    assert [e["event"] for e in results(factory, website)] == [
        "website.failed",
        "website.published",
    ]


def test_render_worker_422_is_not_retried_and_fails_the_publish(
    factory: sessionmaker[Session],
) -> None:
    user, _job, website = ready_website(factory)
    calls: list[httpx.Request] = []
    error = {"error": {"code": "VALIDATION_ERROR", "message": "Invalid", "requestId": "r"}}
    worker = http_worker(lambda _r: httpx.Response(422, json=error), calls)

    body = request_publish(factory, user, website, slug())
    consumer(factory, worker, FakeStorage()).handle(body, 1, "m1")

    assert len(calls) == 1
    row = website_row(factory, website)
    assert (row.status, row.error_code) == ("PUBLISH_FAILED", "PUBLISH_ASSET_ERROR")


def test_redelivered_message_does_not_publish_twice(factory: sessionmaker[Session]) -> None:
    user, _job, website = ready_website(factory)
    body = request_publish(factory, user, website, slug())
    worker, storage = FakeWorker(RENDERED), FakeStorage()
    publisher = consumer(factory, worker, storage)

    assert publisher.handle(body, 1, "m1") is True
    published_at = website_row(factory, website).updated_at
    assert publisher.handle(body, 2, "m1") is True

    # No second render or upload; the website is unchanged; the result is re-emitted
    # with the same content, which Core ignores as a duplicate (BE-18).
    assert len(worker.requests) == 1 and len(storage.order) == 2
    assert website_row(factory, website).updated_at == published_at
    first, again = results(factory, website)
    assert {k: v for k, v in again.items() if k not in ("eventId", "occurredAt")} == {
        k: v for k, v in first.items() if k not in ("eventId", "occurredAt")
    }


def test_stale_or_foreign_messages(factory: sessionmaker[Session]) -> None:
    user, _job, website = ready_website(factory)
    body = json.loads(request_publish(factory, user, website, slug()))
    worker = FakeWorker()
    publisher = consumer(factory, worker, FakeStorage())

    # Another slug: an older attempt. Acknowledged without work.
    assert publisher.handle(json.dumps({**body, "slug": "other-slug"}), 1, "m") is True
    # Unknown website or another user: left for the DLQ.
    assert publisher.handle(json.dumps({**body, "websiteId": str(uuid4())}), 1, "m") is False
    assert publisher.handle(json.dumps({**body, "userId": str(uuid4())}), 1, "m") is False
    # Not a valid event: left for the DLQ.
    assert publisher.handle('{"event": "website.publish.requested"}', 1, "m") is False

    assert worker.requests == []
    assert website_row(factory, website).status == "PUBLISHING"
    assert results(factory, website) == []


class FakeSqs:
    def __init__(self, body: str) -> None:
        self.messages = [
            {
                "Body": body,
                "ReceiptHandle": "handle-1",
                "MessageId": "m1",
                "Attributes": {"ApproximateReceiveCount": "1"},
            }
        ]
        self.deleted: list[str] = []

    def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        assert kwargs["QueueUrl"] == "website-publishing"
        messages, self.messages = self.messages, []
        return {"Messages": messages}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:
        self.deleted.append(ReceiptHandle)


def test_run_once_deletes_the_message_after_commit(factory: sessionmaker[Session]) -> None:
    user, _job, website = ready_website(factory)
    sqs = FakeSqs(request_publish(factory, user, website, slug()))
    publisher = PublishConsumer(
        factory, sqs, "website-publishing", FakeWorker(RENDERED), FakeStorage(), "localhost"
    )

    assert publisher.run_once() is True
    assert sqs.deleted == ["handle-1"]
    assert website_row(factory, website).status == "PUBLISHED"


# -- golden: published HTML equals the preview HTML -------------------------------------

RENDER_WORKER_URL = os.environ.get("RENDER_WORKER_URL", "")


@pytest.fixture
def live_worker() -> Iterator[HttpRenderWorker]:
    if not RENDER_WORKER_URL:
        pytest.skip("RENDER_WORKER_URL is not set (start the render worker first)")
    secret = os.environ.get("INTERNAL_SERVICE_SECRET", "change-me-local-only")
    with httpx.Client() as client:
        yield HttpRenderWorker(RENDER_WORKER_URL, secret, VERSIONS, client)


def test_published_html_equals_the_preview_golden(
    factory: sessionmaker[Session], live_worker: HttpRenderWorker
) -> None:
    """The render worker's parity test ties its golden index.html to the preview
    (body byte-identical, Template System Spec §6). The publisher must upload exactly
    that file for the same draft."""
    user, _job, website = ready_website(factory)
    name = slug()
    storage = FakeStorage()

    consumer(factory, live_worker, storage).handle(
        request_publish(factory, user, website, name), 1, "m1"
    )

    content_type, html = storage.objects[f"{name}/index.html"]
    assert content_type.startswith("text/html")
    assert html.decode() == GOLDEN.read_text(encoding="utf-8")
    assert website_row(factory, website).status == "PUBLISHED"


@pytest.mark.skipif(not os.environ.get("HOSTING_TEST_URL"), reason="requires the hosting stack")
def test_real_publisher_output_is_served_through_local_hosting(
    factory: sessionmaker[Session], live_worker: HttpRenderWorker
) -> None:
    user, _job, website = ready_website(factory)
    name = slug()
    bucket = os.environ.get("S3_BUCKET_PUBLISHED_WEBSITES", "published-websites")
    client = boto3.client(
        "s3",
        endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
        region_name=os.environ.get("AWS_REGION", "eu-central-1"),
        aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
        config=Config(s3={"addressing_style": "path"}),
    )
    try:
        storage = S3SiteStorage(client, bucket)
        publisher = PublishConsumer(
            factory, None, "website-publishing", live_worker, storage, "localtest.me"
        )
        assert publisher.handle(request_publish(factory, user, website, name), 1, "m1")
        published = website_row(factory, website)
        assert published.status == "PUBLISHED"
        assert published.published_url == f"https://{name}.localtest.me"

        with httpx.Client(
            base_url=os.environ["HOSTING_TEST_URL"],
            headers={"Host": f"{name}.localtest.me"},
            trust_env=False,
        ) as browser:
            page = browser.get("/")
            css = browser.get("/assets/style.css")
        assert page.status_code == css.status_code == 200
        assert page.text == GOLDEN.read_text(encoding="utf-8")
        assert css.headers["content-type"].startswith("text/css")
        assert css.content
    finally:
        for batch in client.get_paginator("list_objects_v2").paginate(
            Bucket=bucket, Prefix=f"{name}/"
        ):
            for item in batch.get("Contents", []):
                client.delete_object(Bucket=bucket, Key=item["Key"])
        client.close()
