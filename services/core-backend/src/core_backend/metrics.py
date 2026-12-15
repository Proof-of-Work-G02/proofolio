"""Prometheus metrics for Core (BE-23; Communication Standards §13.2, Failure
Handling Design §9).

Counters and histograms are updated as work happens. State (jobs by status,
failed jobs, outbox backlog, queue depth) is read from PostgreSQL and SQS when
the endpoint is scraped, so it is always current and survives restarts.

Metrics are served on their own port (``CORE_METRICS_PORT``), never on the
public API. Alarm rules on these names: ``infra/monitoring``.
"""

import logging
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from prometheus_client import CollectorRegistry, Counter, Histogram, start_http_server
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import CoreOutbox, Job

logger = logging.getLogger(__name__)
SERVICE = "core-backend"
SQS_STATES = {
    "ApproximateNumberOfMessages": "visible",
    "ApproximateNumberOfMessagesNotVisible": "in_flight",
    "ApproximateNumberOfMessagesDelayed": "delayed",
}

REGISTRY = CollectorRegistry()
HTTP_REQUESTS = Counter(
    "proofolio_http_requests",
    "HTTP responses by method, route template and status code.",
    ["service", "method", "route", "status"],
    registry=REGISTRY,
)
CONSUMER_SECONDS = Histogram(
    "proofolio_consumer_processing_seconds",
    "Time to handle one queue message, by consumer and outcome.",
    ["service", "consumer", "outcome"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
    registry=REGISTRY,
)
WATCHDOG_TIMEOUTS = Counter(
    "proofolio_watchdog_timeouts",
    "Jobs the watchdog failed with TIMEOUT, by the status they were stuck in.",
    ["status"],
    registry=REGISTRY,
)
DLQ_MESSAGES = Counter(
    "proofolio_dlq_messages",
    "Dead-letter messages handled by the DLQ listener, by DLQ and outcome.",
    ["queue", "outcome"],
    registry=REGISTRY,
)


@contextmanager
def timed(consumer: str) -> Iterator[dict[str, str]]:
    """Observe how long the block took; the caller sets ``result["outcome"]``."""
    result = {"outcome": "error"}
    start = perf_counter()
    try:
        yield result
    finally:
        CONSUMER_SECONDS.labels(SERVICE, consumer, result["outcome"]).observe(
            perf_counter() - start
        )


def outbox_gauges(
    service: str, backlog: int, oldest: datetime | None
) -> list[GaugeMetricFamily]:
    if oldest is not None and oldest.tzinfo is None:
        oldest = oldest.replace(tzinfo=UTC)  # SQLite drops the zone.
    age = (datetime.now(UTC) - oldest).total_seconds() if oldest else 0.0
    count = GaugeMetricFamily(
        "proofolio_outbox_backlog", "Outbox rows not yet sent.", labels=["service"]
    )
    count.add_metric([service], backlog)
    oldest_age = GaugeMetricFamily(
        "proofolio_outbox_oldest_age_seconds",
        "Age of the oldest unsent outbox row (0 when there is none).",
        labels=["service"],
    )
    oldest_age.add_metric([service], max(age, 0.0))
    return [count, oldest_age]


def queue_depth(sqs: Any, queues: Mapping[str, str]) -> GaugeMetricFamily:
    depth = GaugeMetricFamily(
        "proofolio_sqs_messages",
        "SQS queue depth by queue and state (visible, in_flight, delayed).",
        labels=["queue", "state"],
    )
    for name, url in queues.items():
        attributes = sqs.get_queue_attributes(
            QueueUrl=url, AttributeNames=list(SQS_STATES)
        )["Attributes"]
        for attribute, state in SQS_STATES.items():
            depth.add_metric([name, state], int(attributes.get(attribute, 0)))
    return depth


class SourcesCollector(Collector):
    """Gauges read at scrape time. A source that fails is reported, not raised."""

    def __init__(self, sources: Mapping[str, Callable[[], list[Metric]]]) -> None:
        self.sources = sources

    def describe(self) -> list[Metric]:
        return []  # Never query PostgreSQL or SQS on registration.

    def collect(self) -> Iterator[Metric]:
        up = GaugeMetricFamily(
            "proofolio_metrics_source_up",
            "1 when the source was read in this scrape, 0 when it failed.",
            labels=["service", "source"],
        )
        for source, read in self.sources.items():
            try:
                families = read()
            except Exception:
                logger.warning(
                    "Metrics source unavailable",
                    exc_info=True,
                    extra={"event": "metrics.source_failed", "outcome": source},
                )
                up.add_metric([SERVICE, source], 0)
                continue
            up.add_metric([SERVICE, source], 1)
            yield from families
        yield up


def database_metrics(factory: sessionmaker[Session]) -> list[Metric]:
    jobs = GaugeMetricFamily(
        "proofolio_jobs",
        "Jobs by current status (final: PREVIEW_READY, PUBLISHED, FAILED).",
        labels=["status"],
    )
    failed = GaugeMetricFamily(
        "proofolio_failed_jobs",
        "FAILED jobs by failed_stage and error_code (failed-jobs dashboard).",
        labels=["failed_stage", "error_code"],
    )
    with factory() as db:
        for status, count in db.execute(
            select(Job.status, func.count()).group_by(Job.status)
        ):
            jobs.add_metric([status], count)
        for stage, code, count in db.execute(
            select(Job.failed_stage, Job.error_code, func.count())
            .where(Job.status == "FAILED")
            .group_by(Job.failed_stage, Job.error_code)
        ):
            failed.add_metric([stage or "", code or ""], count)
        backlog, oldest = db.execute(
            select(func.count(), func.min(CoreOutbox.created_at)).where(
                CoreOutbox.sent_at.is_(None)
            )
        ).one()
    return [jobs, failed, *outbox_gauges(SERVICE, backlog, oldest)]


def serve(
    port: int, factory: sessionmaker[Session], sqs: Any, queues: Mapping[str, str]
) -> Callable[[], None]:
    """Start the metrics endpoint in a daemon thread; returns a stop function."""
    collector = SourcesCollector(
        {
            "database": lambda: database_metrics(factory),
            "sqs": lambda: [queue_depth(sqs, queues)],
        }
    )
    REGISTRY.register(collector)
    server, _thread = start_http_server(port, registry=REGISTRY)
    logger.info("Metrics endpoint started", extra={"event": "metrics.started"})

    def stop() -> None:
        server.shutdown()
        REGISTRY.unregister(collector)

    return stop
