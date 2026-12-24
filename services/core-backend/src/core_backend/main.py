import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from typing import Any, Literal
from uuid import UUID

import boto3
from botocore.config import Config
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from proofolio_outbox import OutboxRelay
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from core_backend import metrics
from core_backend.aggregation import ProfileAggregator
from core_backend.auth import router as auth_router
from core_backend.auth import session_factory
from core_backend.config import Settings
from core_backend.db_models import CoreOutbox, Job
from core_backend.dlq import DlqListener
from core_backend.errors import handle_http_error, handle_validation_error
from core_backend.ingestion import InvalidFields, handle_invalid_fields
from core_backend.ingestion import router as ingestion_router
from core_backend.jobs import router as jobs_router
from core_backend.logging import log_context, message_ids
from core_backend.manage import router as manage_router
from core_backend.middleware import (
    REQUEST_ID_HEADER,
    CoreCORSMiddleware,
    RequestContextMiddleware,
    SessionSecurityMiddleware,
    UnexpectedErrorMiddleware,
)
from core_backend.orchestration import create_job
from core_backend.preview import router as preview_router
from core_backend.publish import router as publish_router
from core_backend.results import (
    ProcessingResultsHandler,
    ResultsConsumer,
    s3_result_store,
)
from core_backend.retry import prepare_generation_retry
from core_backend.retry import router as retry_router
from core_backend.sections import router as sections_router
from core_backend.templates import load_registry
from core_backend.templates import router as templates_router
from core_backend.watchdog import Watchdog
from core_backend.websites import router as websites_router

logger = logging.getLogger(__name__)
RESULTS_WAIT_SECONDS = 20  # SQS long poll


def _job_dispatched(db: Session, row: CoreOutbox) -> None:
    """Advance only after every request event for this job was sent."""
    if row.event_type not in {
        "cv.extract.requested",
        "github.analyze.requested",
        "linkedin.extract.requested",
    }:
        return
    job_id = UUID(str(row.payload["jobId"]))
    # Serialize completion checks across relay instances for the same job.
    db.execute(
        select(Job.__table__.c.id).where(Job.__table__.c.id == job_id).with_for_update()
    ).scalar_one()
    # Flush the current sent_at before checking the other events.
    db.flush()
    pending = db.scalar(
        select(func.count())
        .select_from(CoreOutbox)
        .where(
            CoreOutbox.payload["jobId"].as_string() == row.payload["jobId"],
            CoreOutbox.sent_at.is_(None),
        )
    )
    if pending == 0:
        db.execute(
            update(Job)
            .where(
                Job.__table__.c.id == job_id,
                Job.status == "QUEUED",
            )
            .values(status="PROCESSING", status_changed_at=func.now())
        )


def _outbox_sent(db: Session, row: CoreOutbox) -> None:
    """Log every event Core sends with the ids from its payload (BE-23)."""
    with log_context(**message_ids(row.payload)):
        logger.info(
            "outbox event sent",
            extra={"event": "outbox.sent", "queue": row.queue},
        )
    _job_dispatched(db, row)


def _queues(settings: Settings) -> dict[str, str]:
    """Every queue and DLQ, for the queue depth metric."""
    names = (
        "cv_extraction",
        "github_analysis",
        "linkedin_extraction",
        "website_generation",
        "website_publishing",
        "processing_results",
    )
    queues = {}
    for name in names:
        queue = name.replace("_", "-")
        queues[queue] = str(getattr(settings, f"sqs_queue_url_{name}"))
        queues[f"{queue}-dlq"] = str(getattr(settings, f"sqs_dlq_url_{name}"))
    return queues


def _sqs(settings: Settings) -> Any:
    return boto3.client(
        "sqs",
        endpoint_url=str(settings.aws_endpoint_url_sqs)
        if settings.aws_endpoint_url_sqs
        else None,
        region_name=settings.aws_region,
        config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 1}),
    )


async def _relay_loop(app: FastAPI, settings: Settings) -> None:
    queue_urls = {
        "cv-extraction": str(settings.sqs_queue_url_cv_extraction),
        "github-analysis": str(settings.sqs_queue_url_github_analysis),
        "linkedin-extraction": str(settings.sqs_queue_url_linkedin_extraction),
        "website-generation": str(settings.sqs_queue_url_website_generation),
    }
    sqs = boto3.client(
        "sqs",
        endpoint_url=str(settings.aws_endpoint_url_sqs)
        if settings.aws_endpoint_url_sqs
        else None,
        region_name=settings.aws_region,
    )
    relay = OutboxRelay(
        session_factory(app),
        CoreOutbox,
        queue_urls,
        sqs,
        _outbox_sent,
        before_send=lambda db, row: prepare_generation_retry(db, row, settings),
    )
    while True:
        try:
            attempted = await asyncio.to_thread(relay.run_once)
        except Exception:
            logger.exception("Outbox relay failed")
            attempted = False
        if not attempted:
            await asyncio.sleep(1)


def _start_background_workers(app: FastAPI, settings: Settings) -> threading.Event:
    """Run the results consumer, DLQ listener and watchdog in daemon threads.

    A long poll cannot be interrupted, so shutdown only sets the stop flag and
    never waits for the threads; each exits after its current pass.
    """
    sqs = boto3.client(
        "sqs",
        endpoint_url=str(settings.aws_endpoint_url_sqs)
        if settings.aws_endpoint_url_sqs
        else None,
        region_name=settings.aws_region,
        config=Config(
            connect_timeout=5,
            read_timeout=RESULTS_WAIT_SECONDS + 10,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    store = s3_result_store(settings)
    factory = session_factory(app)
    # Tests may replace Profile Aggregation (BE-15) through app state.
    aggregate = getattr(app.state, "aggregate", None) or ProfileAggregator(
        factory, store
    )
    handler = ProcessingResultsHandler(factory, store, aggregate)
    consumer = ResultsConsumer(
        sqs,
        str(settings.sqs_queue_url_processing_results),
        handler,
        wait_seconds=RESULTS_WAIT_SECONDS,
    )
    listener = DlqListener(
        sqs,
        {
            "cv-extraction-dlq": str(settings.sqs_dlq_url_cv_extraction),
            "github-analysis-dlq": str(settings.sqs_dlq_url_github_analysis),
            "linkedin-extraction-dlq": str(settings.sqs_dlq_url_linkedin_extraction),
            "website-generation-dlq": str(settings.sqs_dlq_url_website_generation),
            "website-publishing-dlq": str(settings.sqs_dlq_url_website_publishing),
            "processing-results-dlq": str(settings.sqs_dlq_url_processing_results),
        },
        factory,
        aggregate,
    )
    watchdog = Watchdog(
        factory,
        aggregate,
        {
            status: timedelta(seconds=seconds)
            for status, seconds in (
                ("QUEUED", settings.watchdog_queued_timeout_seconds),
                ("PROCESSING", settings.watchdog_processing_timeout_seconds),
                ("AGGREGATING", settings.watchdog_aggregating_timeout_seconds),
                ("GENERATING", settings.watchdog_generating_timeout_seconds),
                ("PUBLISHING", settings.watchdog_publishing_timeout_seconds),
            )
        },
    )
    stop = threading.Event()
    for name, target, args in (
        ("processing-results", consumer.run, (stop,)),
        ("dlq-listener", listener.run, (stop, settings.dlq_poll_interval_seconds)),
        ("watchdog", watchdog.run, (stop, settings.watchdog_interval_seconds)),
    ):
        threading.Thread(target=target, args=args, name=name, daemon=True).start()
    return stop


def create_app(settings: Settings) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        load_registry()  # Fail at startup, not on the first request.
        relay = asyncio.create_task(_relay_loop(app, settings))
        workers = _start_background_workers(app, settings)
        stop_metrics = (
            metrics.serve(
                settings.core_metrics_port,
                session_factory(app),
                _sqs(settings),
                _queues(settings),
            )
            if settings.core_metrics_port
            else None
        )
        try:
            yield
        finally:
            if stop_metrics is not None:
                stop_metrics()
            workers.set()
            relay.cancel()
            with suppress(asyncio.CancelledError):
                await relay

    app = FastAPI(openapi_url=None, redirect_slashes=False, lifespan=lifespan)
    app.state.settings = settings
    app.state.job_creator = lambda sources: create_job(sources, session_factory(app))
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(InvalidFields, handle_invalid_fields)
    app.add_middleware(SessionSecurityMiddleware)
    app.add_middleware(UnexpectedErrorMiddleware)
    app.add_middleware(
        CoreCORSMiddleware,
        allow_origins=[str(settings.frontend_url).removesuffix("/")],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(auth_router)
    app.include_router(ingestion_router)
    app.include_router(jobs_router)
    app.include_router(retry_router)
    app.include_router(websites_router)
    app.include_router(preview_router)
    app.include_router(publish_router)
    app.include_router(sections_router)
    app.include_router(manage_router)
    app.include_router(templates_router)

    @app.get("/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
