import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any, Literal
from uuid import uuid4

import boto3
from botocore.config import Config
from fastapi import FastAPI
from proofolio_db.migrations import psycopg_url
from proofolio_outbox import OutboxRelay
from proofolio_templates import latest_templates
from proofolio_worker.logging import log_context
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from website_generator import generate_draft
from website_service import metrics
from website_service.config import Settings
from website_service.consumer import Generator, ProfileReadyConsumer
from website_service.db_models import WebsiteOutbox
from website_service.edit import router as edit_router
from website_service.generation import RESULTS_QUEUE, GenerationStore
from website_service.manage import router as manage_router
from website_service.metrics import HTTP_REQUESTS, SERVICE
from website_service.preview import router as preview_router
from website_service.publish import PUBLISH_EVENT, PUBLISH_QUEUE
from website_service.publish import router as publish_router
from website_service.publisher import (
    HttpRenderWorker,
    LambdaRenderWorker,
    PublishConsumer,
    RenderWorker,
    S3SiteStorage,
)
from website_service.retry import router as retry_router
from website_service.validation import validator
from website_service.websites import router as websites_router

logger = logging.getLogger(__name__)
REQUEST_ID_HEADER = "X-Request-Id"


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        if not (request_id.strip() and request_id.isascii() and request_id.isprintable()):
            request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
                status = message["status"]
                # Routing has filled in the route and its path parameters.
                route = getattr(scope.get("route"), "path", "unmatched")
                HTTP_REQUESTS.labels(SERVICE, scope["method"], route, status).inc()
                with log_context(websiteId=scope.get("path_params", {}).get("websiteId")):
                    logger.info(
                        "HTTP response started",
                        extra={"event": "http.response", "statusCode": status},
                    )
            await send(message)

        with log_context(requestId=request_id):
            await self.app(scope, receive, send_with_request_id)


def _publisher(
    settings: Settings, factory: sessionmaker[Session], sqs: Any
) -> PublishConsumer | None:
    """The website.publish.requested consumer, or None when it is not configured."""
    worker: RenderWorker | None = None
    versions = settings.allowed_renderer_versions
    if settings.render_worker_lambda_function:
        client = boto3.client(
            "lambda",
            region_name=settings.aws_region,
            # One attempt per call: the publisher retries (Failure Handling Design §5).
            config=Config(connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 1}),
        )
        worker = LambdaRenderWorker(client, settings.render_worker_lambda_function, versions)
    elif settings.render_worker_url:
        worker = HttpRenderWorker(
            str(settings.render_worker_url),
            settings.internal_service_secret.get_secret_value(),
            versions,
        )
    if worker is None or not (
        settings.s3_bucket_published_websites and settings.public_site_domain and versions
    ):
        logger.warning(
            "Publisher disabled: set a render worker, S3_BUCKET_PUBLISHED_WEBSITES, "
            "PUBLIC_SITE_DOMAIN and RENDERER_ALLOWED_VERSIONS",
            extra={"event": "publisher.disabled"},
        )
        return None
    return PublishConsumer(
        factory,
        sqs,
        str(settings.sqs_queue_url_website_publishing),
        worker,
        S3SiteStorage(_s3(settings), settings.s3_bucket_published_websites),
        settings.public_site_domain,
    )


def _s3(settings: Settings) -> Any:
    return boto3.client(
        "s3",
        region_name=settings.aws_region,
        endpoint_url=str(settings.aws_endpoint_url_s3) if settings.aws_endpoint_url_s3 else None,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=(
            settings.s3_secret_access_key.get_secret_value()
            if settings.s3_secret_access_key
            else None
        ),
        config=Config(
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 3, "mode": "standard"},
            s3={"addressing_style": "path"},
        ),
    )


def _outbox_sent(_db: Session, row: WebsiteOutbox) -> None:
    """Log every event the Website Service sends, with the ids from its payload."""
    payload = row.payload if isinstance(row.payload, dict) else {}
    ids = {
        name: value
        for name in ("jobId", "eventId", "websiteId", "profileId")
        if isinstance(value := payload.get(name), str)
    }
    with log_context(**ids):
        logger.info(
            "outbox event sent",
            extra={"event": "outbox.sent", "eventType": row.event_type, "queue": row.queue},
        )


async def _run_loop(run_once: Callable[[], bool], stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if await asyncio.to_thread(run_once):
                continue
        except Exception:
            logger.exception("Background iteration failed", extra={"event": run_once.__qualname__})
        try:
            await asyncio.wait_for(stop.wait(), timeout=1)
        except TimeoutError:
            pass


def create_app(settings: Settings, generator: Generator = generate_draft) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        templates = latest_templates()
        for name in (
            "events/profile.ready",
            "events/website.generated",
            "events/website.failed",
            "events/website.published",
            "http/render-request",
            "http/render-response",
            f"events/{PUBLISH_EVENT}",
            "http/publish-response",
            "http/website-unpublish-response",
            "http/website-preview",
            "http/internal-website-list-response",
            "profile/unified-profile",
            "website/website-draft",
        ):
            validator(name)
        engine = create_engine(
            psycopg_url(str(settings.database_url)), pool_pre_ping=True, hide_parameters=True
        )
        try:
            sqs = boto3.client(
                "sqs",
                endpoint_url=str(settings.aws_endpoint_url_sqs)
                if settings.aws_endpoint_url_sqs
                else None,
                region_name=settings.aws_region,
                config=Config(
                    connect_timeout=5, read_timeout=15, retries={"total_max_attempts": 2}
                ),
            )
            factory = sessionmaker(engine)
            app.state.session_factory = factory
            bucket = settings.s3_bucket_published_websites
            app.state.site_storage = S3SiteStorage(_s3(settings), bucket) if bucket else None
            consumer = ProfileReadyConsumer(
                GenerationStore(factory),
                sqs,
                str(settings.sqs_queue_url_website_generation),
                str(settings.sqs_dlq_url_website_generation),
                templates,
                generator,
            )
            relay = OutboxRelay(
                factory,
                WebsiteOutbox,
                {
                    RESULTS_QUEUE: str(settings.sqs_queue_url_processing_results),
                    PUBLISH_QUEUE: str(settings.sqs_queue_url_website_publishing),
                },
                sqs,
                _outbox_sent,
            )
            stop_metrics = (
                metrics.serve(settings.website_metrics_port, factory)
                if settings.website_metrics_port
                else None
            )
            stop = asyncio.Event()
            try:
                async with asyncio.TaskGroup() as tasks:
                    tasks.create_task(_run_loop(consumer.run_once, stop))
                    tasks.create_task(_run_loop(relay.run_once, stop))
                    publisher = _publisher(settings, factory, sqs)
                    if publisher is not None:
                        tasks.create_task(_run_loop(publisher.run_once, stop))
                    try:
                        yield
                    finally:
                        stop.set()
                        if stop_metrics is not None:
                            stop_metrics()
            finally:
                sqs.close()
        finally:
            engine.dispose()

    app = FastAPI(openapi_url=None, redirect_slashes=False, lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware)
    app.include_router(preview_router)
    app.include_router(edit_router)
    app.include_router(manage_router)
    app.include_router(publish_router)
    app.include_router(retry_router)
    app.include_router(websites_router)

    @app.get("/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
