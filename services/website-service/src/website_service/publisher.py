"""Publish an approved draft as a static site (BE-21).

Consumes ``website.publish.requested`` from ``website-publishing``. Website Service
§2.2, Template System Spec §6, Failure Handling Design §3.4-§3.5, §5 and §6.4,
SQS Event Contracts, render worker contract (FE-33).

1. Validate the message and load the website. A message for a website that is
   already ``PUBLISHED`` under the same slug re-emits ``website.published``; a stale
   message (another slug, ``PUBLISH_FAILED``, ``UNPUBLISHED``) is acknowledged.
2. Re-validate the stored draft and render it with the stored ``template_version``
   through the render worker: HTTP (HMAC, BE-10) in Docker Compose, Lambda invoke
   (IAM) on AWS. 10 s per call, up to 3 retries with backoff on 5xx or timeout;
   any other answer is permanent. Payload and response must fit 6 MB.
3. Upload every file to ``published-websites/{slug}/{path}``, ``index.html`` last,
   so a half-finished upload is never served.
4. In one transaction, move the website ``PUBLISHING -> PUBLISHED`` (or
   ``PUBLISH_FAILED``) and write ``website.published`` (or ``website.failed``) to the
   outbox. Then delete the message.

A retry through the publish endpoint (BE-20) moves the website back to
``PUBLISHING`` with the same slug; uploads overwrite the same keys, so it resumes
safely.
"""

import base64
import binascii
import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError
from jsonschema import ValidationError as SchemaError
from proofolio_contracts.models import ErrorCode, WebsitePublishRequested, WebsiteStatus
from proofolio_http_auth import sign_request
from proofolio_worker.logging import log_context
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from website_service.db_models import Website, WebsiteOutbox, core_profiles
from website_service.generation import RESULTS_QUEUE
from website_service.metrics import timed
from website_service.validation import validator

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 6 * 1024 * 1024  # AWS Lambda request and response limit
RENDER_TIMEOUT_SECONDS = 10.0
RENDER_BACKOFF_SECONDS = (0.5, 1.0, 2.0)  # one wait per retry: 3 retries
INDEX = "index.html"
FAILURE_MESSAGE = "We could not publish your website. Please try again."
# Media type per file extension. Anything else, including JavaScript, is rejected:
# published sites ship no client-side JavaScript (Template System Spec §6).
CONTENT_TYPES = {
    "html": "text/html",
    "css": "text/css",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "svg": "image/svg+xml",
    "ico": "image/x-icon",
    "woff": "font/woff",
    "woff2": "font/woff2",
    "txt": "text/plain",
}
# Render worker error codes that are a property of the request, not of the call.
PERMANENT_WORKER_CODES = frozenset({"VALIDATION_ERROR", "NOT_FOUND", "FILE_TOO_LARGE"})


class PublishFailed(Exception):
    """A failure that ends this publish attempt with ``PUBLISH_FAILED``."""

    def __init__(self, code: ErrorCode, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason  # for logs only; never sent to the user


class _Retryable(Exception):
    """A 5xx, a crash or a timeout: the render call may be repeated."""

    def __init__(self, reason: str, *, timeout: bool) -> None:
        super().__init__(reason)
        self.timeout = timeout


@dataclass(frozen=True)
class RenderedFile:
    path: str
    content_type: str
    body: bytes


@dataclass(frozen=True)
class Rendered:
    files: tuple[RenderedFile, ...]
    renderer_version: str


class RenderWorker(Protocol):
    def render(self, request: dict[str, JsonValue]) -> Rendered: ...


# -- render worker ----------------------------------------------------------------


def _encode(request: dict[str, JsonValue]) -> bytes:
    body = json.dumps(request, separators=(",", ":"), ensure_ascii=False).encode()
    if len(body) > MAX_PAYLOAD_BYTES:
        raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "render request over 6 MB")
    return body


def _with_retries(call: Callable[[], Rendered], sleep: Callable[[float], None]) -> Rendered:
    last: _Retryable | None = None
    for attempt in range(len(RENDER_BACKOFF_SECONDS) + 1):
        if attempt:
            sleep(RENDER_BACKOFF_SECONDS[attempt - 1])
        try:
            return call()
        except _Retryable as exc:
            logger.warning(
                "Render call failed, retrying",
                extra={"event": "render.retry", "attempt": attempt + 1, "reason": str(exc)},
            )
            last = exc
    assert last is not None
    code = ErrorCode.TIMEOUT if last.timeout else ErrorCode.RETRIES_EXHAUSTED
    raise PublishFailed(code, f"render worker unavailable: {last}")


def _media_type(content_type: str) -> str:
    return content_type.split(";", 1)[0].strip().lower()


def parse_render_response(
    data: Any, renderer_version: str | None, allowed_versions: Sequence[str]
) -> Rendered:
    """Check a render worker answer and decode its files."""
    try:
        validator("http/render-response").validate(data)
    except SchemaError as err:
        raise PublishFailed(
            ErrorCode.PUBLISH_ASSET_ERROR, "render response fails its schema"
        ) from err
    version = renderer_version or data.get("rendererVersion")
    if version not in allowed_versions:
        raise PublishFailed(
            ErrorCode.PUBLISH_ASSET_ERROR, f"renderer version {version!r} is not allowed"
        )
    files: list[RenderedFile] = []
    for item in data["files"]:
        path, content_type = item["path"], item["contentType"]
        extension = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if CONTENT_TYPES.get(extension) != _media_type(content_type):
            raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, f"unexpected file type for {path}")
        try:
            body = base64.b64decode(item["contentBase64"], validate=True)
        except (binascii.Error, ValueError) as err:
            raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, f"bad base64 in {path}") from err
        if extension == "html" and b"<script" in body.lower():
            raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, f"{path} contains a script")
        files.append(RenderedFile(path, content_type, body))
    paths = [file.path for file in files]
    if len(set(paths)) != len(paths) or INDEX not in paths:
        raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "render response file list is invalid")
    return Rendered(tuple(files), str(version))


class HttpRenderWorker:
    """``POST /render`` on the local container, HMAC-signed (BE-10)."""

    def __init__(
        self,
        base_url: str,
        secret: str,
        allowed_versions: Sequence[str],
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = base_url.rstrip("/") + "/render"
        self.secret = secret
        self.allowed_versions = tuple(allowed_versions)
        self.client = client or httpx.Client()
        self.sleep = sleep

    def render(self, request: dict[str, JsonValue]) -> Rendered:
        body = _encode(request)

        def call() -> Rendered:
            timestamp = str(int(time.time()))  # signed per attempt: 60 s window
            headers = {
                "Content-Type": "application/json",
                "X-Service-Timestamp": timestamp,
                "X-Service-Signature": sign_request(
                    self.secret, "POST", "/render", timestamp, body
                ),
            }
            try:
                response = self.client.post(
                    self.url, content=body, headers=headers, timeout=RENDER_TIMEOUT_SECONDS
                )
            except httpx.TimeoutException as err:
                raise _Retryable("timeout", timeout=True) from err
            except httpx.TransportError as err:
                raise _Retryable(type(err).__name__, timeout=False) from err
            if response.status_code >= 500:
                raise _Retryable(f"HTTP {response.status_code}", timeout=False)
            if response.status_code != 200:
                # 422 (invalid draft), 404 (unknown template), 401, 413: permanent.
                raise PublishFailed(
                    ErrorCode.PUBLISH_ASSET_ERROR,
                    f"render worker answered HTTP {response.status_code}",
                )
            if len(response.content) > MAX_PAYLOAD_BYTES:
                raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "render response over 6 MB")
            try:
                data = response.json()
            except ValueError as err:
                raise PublishFailed(
                    ErrorCode.PUBLISH_ASSET_ERROR, "render response is not JSON"
                ) from err
            return parse_render_response(
                data, response.headers.get("X-Renderer-Version"), self.allowed_versions
            )

        return _with_retries(call, self.sleep)


class LambdaRenderWorker:
    """Lambda invoke of the render worker image (decision D2), authorized by IAM."""

    def __init__(
        self,
        client: Any,
        function_name: str,
        allowed_versions: Sequence[str],
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.client = client  # botocore Lambda client, read timeout 10 s, no own retries
        self.function_name = function_name
        self.allowed_versions = tuple(allowed_versions)
        self.sleep = sleep

    def render(self, request: dict[str, JsonValue]) -> Rendered:
        body = _encode(request)

        def call() -> Rendered:
            try:
                result = self.client.invoke(
                    FunctionName=self.function_name,
                    InvocationType="RequestResponse",
                    Payload=body,
                )
            except (ReadTimeoutError, ConnectTimeoutError) as err:
                raise _Retryable("timeout", timeout=True) from err
            except ClientError as err:
                status = err.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
                code = err.response.get("Error", {}).get("Code", "")
                if status >= 500 or code == "TooManyRequestsException":
                    raise _Retryable(code or f"HTTP {status}", timeout=False) from err
                raise PublishFailed(
                    ErrorCode.PUBLISH_ASSET_ERROR, f"Lambda invoke rejected: {code}"
                ) from err
            except BotoCoreError as err:
                raise _Retryable(type(err).__name__, timeout=False) from err
            payload = result["Payload"].read()
            if len(payload) > MAX_PAYLOAD_BYTES:
                raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "render response over 6 MB")
            if result.get("FunctionError"):
                raise _Retryable(f"function error {result['FunctionError']}", timeout=False)
            try:
                data = json.loads(payload)
            except ValueError as err:
                raise PublishFailed(
                    ErrorCode.PUBLISH_ASSET_ERROR, "render response is not JSON"
                ) from err
            # Lambda has no status code: an ErrorResponse body carries error.code.
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                code = str(data["error"].get("code"))
                if code in PERMANENT_WORKER_CODES:
                    raise PublishFailed(
                        ErrorCode.PUBLISH_ASSET_ERROR, f"render worker answered {code}"
                    )
                raise _Retryable(f"render worker answered {code}", timeout=False)
            return parse_render_response(data, None, self.allowed_versions)

        return _with_retries(call, self.sleep)


# -- storage ------------------------------------------------------------------------


class SiteStorage(Protocol):
    def upload(self, slug: str, files: Sequence[RenderedFile]) -> None: ...

    def delete(self, slug: str) -> None: ...


def upload_order(files: Sequence[RenderedFile]) -> list[RenderedFile]:
    """Every asset first, ``index.html`` last: the site is not served before then."""
    return [f for f in files if f.path != INDEX] + [f for f in files if f.path == INDEX]


class S3SiteStorage:
    def __init__(self, client: Any, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def upload(self, slug: str, files: Sequence[RenderedFile]) -> None:
        for file in upload_order(files):
            self.client.put_object(
                Bucket=self.bucket,
                Key=f"{slug}/{file.path}",
                Body=file.body,
                ContentType=file.content_type,
            )

    def delete(self, slug: str) -> None:
        """Remove every file of a site, ``index.html`` first so it stops being served."""
        prefix = f"{slug}/"
        self.client.delete_object(Bucket=self.bucket, Key=f"{prefix}{INDEX}")
        pages = self.client.get_paginator("list_objects_v2")
        for page in pages.paginate(Bucket=self.bucket, Prefix=prefix):
            for item in page.get("Contents", []):
                self.client.delete_object(Bucket=self.bucket, Key=item["Key"])


# -- consumer -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Task:
    website_id: UUID
    profile_id: UUID
    template_id: str
    template_version: str | None
    draft: dict[str, JsonValue]


class PublishConsumer:
    def __init__(
        self,
        factory: sessionmaker[Session],
        sqs: Any,
        queue_url: str,
        worker: RenderWorker,
        storage: SiteStorage,
        public_site_domain: str,
    ) -> None:
        self.factory = factory
        self.sqs = sqs
        self.queue_url = queue_url
        self.worker = worker
        self.storage = storage
        self.public_site_domain = public_site_domain

    def run_once(self) -> bool:
        messages = self.sqs.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=1,
            WaitTimeSeconds=10,
            AttributeNames=["ApproximateReceiveCount"],
        ).get("Messages", [])
        for message in messages:
            receive_count = int(message.get("Attributes", {}).get("ApproximateReceiveCount", 1))
            with timed("website-publishing") as result:
                deleted = self.handle(message["Body"], receive_count, message["MessageId"])
                result["outcome"] = "deleted" if deleted else "kept"
            if deleted:
                self.sqs.delete_message(
                    QueueUrl=self.queue_url, ReceiptHandle=message["ReceiptHandle"]
                )
        return bool(messages)

    def handle(self, body: str, receive_count: int, message_id: str) -> bool:
        """Return True when the message may be deleted. Database errors propagate and
        leave it for redelivery; poison and unknown websites reach the DLQ."""
        try:
            payload = json.loads(body)
            validator("events/website.publish.requested").validate(payload)
            event = WebsitePublishRequested.model_validate(payload)
            website_id, user_id, job_id = (
                UUID(event.websiteId),
                UUID(event.userId),
                UUID(event.jobId),
            )
        except (ValueError, SchemaError, ValidationError):
            logger.warning("Invalid website.publish.requested", extra={"messageId": message_id})
            return False

        with log_context(jobId=event.jobId, eventId=str(event.eventId), websiteId=event.websiteId):
            task = self._load(event, website_id, user_id, job_id)
            if isinstance(task, bool):
                return task
            try:
                url = self._publish(task, event.slug)
            except PublishFailed as failure:
                logger.warning(
                    "Website publishing failed",
                    extra={
                        "event": "website.publish",
                        "errorCode": failure.code,
                        "reason": failure.reason,
                    },
                )
                self._finish(event, task, receive_count, failure=failure)
            else:
                self._finish(event, task, receive_count, url=url)
            return True

    def _load(
        self, event: WebsitePublishRequested, website_id: UUID, user_id: UUID, job_id: UUID
    ) -> _Task | bool:
        """The work to do, or whether the message may be deleted without it."""
        with self.factory.begin() as db:
            website = db.get(Website, website_id)
            job = (
                db.scalar(
                    select(core_profiles.c.job_id).where(core_profiles.c.id == website.profile_id)
                )
                if website is not None
                else None
            )
            if website is None or website.user_id != user_id or job != job_id:
                logger.warning("Website, owner and job did not match")
                return False  # reaches website-publishing-dlq after 3 receives
            same_slug = website.slug == event.slug
            if website.status == WebsiteStatus.PUBLISHED and same_slug:
                # Redelivery after success: report the result again, publish nothing.
                assert website.published_url is not None
                self._emit_published(db, event, website.published_url)
                logger.info("Website already published; result re-emitted")
                return True
            if website.status != WebsiteStatus.PUBLISHING or not same_slug:
                logger.info(
                    "Stale publish request ignored",
                    extra={
                        "event": "website.publish",
                        "outcome": "ignored",
                        "status": website.status,
                    },
                )
                return True
            draft = website.draft_content
            return _Task(
                website_id=website.id,
                profile_id=website.profile_id,
                template_id=website.template_id,
                template_version=website.template_version,
                draft=draft if isinstance(draft, dict) else {},
            )

    def _publish(self, task: _Task, slug: str) -> str:
        if task.template_version is None:
            raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "no stored template version")
        draft: dict[str, JsonValue] = {
            "schemaVersion": task.draft.get("schemaVersion"),
            "websiteId": str(task.website_id),
            "profileId": str(task.profile_id),
            "templateId": task.template_id,
            "templateVersion": task.template_version,
            "content": task.draft.get("content"),
        }
        request: dict[str, JsonValue] = {
            "draft": draft,
            "templateId": task.template_id,
            "templateVersion": task.template_version,
        }
        try:
            validator("website/website-draft").validate(draft)
            validator("http/render-request").validate(request)
        except SchemaError as err:
            raise PublishFailed(
                ErrorCode.PUBLISH_ASSET_ERROR, "stored draft fails its schema"
            ) from err
        rendered = self.worker.render(request)
        try:
            self.storage.upload(slug, rendered.files)
        except (BotoCoreError, ClientError) as err:
            raise PublishFailed(ErrorCode.PUBLISH_ASSET_ERROR, "upload failed") from err
        logger.info(
            "Website files uploaded",
            extra={
                "event": "website.upload",
                "files": len(rendered.files),
                "rendererVersion": rendered.renderer_version,
            },
        )
        return f"https://{slug}.{self.public_site_domain}"

    def _finish(
        self,
        event: WebsitePublishRequested,
        task: _Task,
        receive_count: int,
        *,
        url: str | None = None,
        failure: PublishFailed | None = None,
    ) -> None:
        with self.factory.begin() as db:
            website = db.scalar(
                select(Website).where(Website.id == task.website_id).with_for_update()
            )
            if (
                website is None
                or website.status != WebsiteStatus.PUBLISHING
                or website.slug != event.slug
            ):
                # Another delivery finished first, or the attempt was superseded.
                logger.info("Publish outcome already recorded", extra={"outcome": "ignored"})
                return
            now = datetime.now(UTC)
            website.updated_at = now
            if failure is None:
                assert url is not None
                website.status = WebsiteStatus.PUBLISHED
                website.s3_path = f"{event.slug}/"
                website.published_url = url
                website.error_code = website.error_message = None
                self._emit_published(db, event, url)
                logger.info("Website published", extra={"event": "website.published"})
                return
            website.status = WebsiteStatus.PUBLISH_FAILED
            website.error_code = failure.code
            website.error_message = FAILURE_MESSAGE
            payload: dict[str, JsonValue] = {
                **_header("website.failed", event, now),
                "profileId": str(task.profile_id),
                "websiteId": event.websiteId,
                "stage": "WEBSITE_PUBLISHING",
                "errorCode": failure.code,
                "errorMessage": FAILURE_MESSAGE,
                "retryable": True,
                "attempts": max(receive_count, 1),
            }
            validator("events/website.failed").validate(payload)
            db.add(WebsiteOutbox(queue=RESULTS_QUEUE, event_type="website.failed", payload=payload))

    @staticmethod
    def _emit_published(db: Session, event: WebsitePublishRequested, url: str) -> None:
        payload: dict[str, JsonValue] = {
            **_header("website.published", event, datetime.now(UTC)),
            "websiteId": event.websiteId,
            "slug": event.slug,
            "status": WebsiteStatus.PUBLISHED,
            "url": url,
        }
        validator("events/website.published").validate(payload)
        db.add(WebsiteOutbox(queue=RESULTS_QUEUE, event_type="website.published", payload=payload))


def _header(name: str, event: WebsitePublishRequested, now: datetime) -> dict[str, JsonValue]:
    return {
        "schemaVersion": 1,
        "eventId": str(uuid4()),
        "event": name,
        "occurredAt": now.isoformat().replace("+00:00", "Z"),
        "jobId": event.jobId,
        "userId": event.userId,
    }
