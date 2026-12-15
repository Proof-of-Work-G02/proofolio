"""Prometheus metrics for the Website Service (BE-23).

The same metric names as Core, with ``service="website-service"``, so one
dashboard and one set of alarms (``infra/monitoring``) cover both. Served on
their own port (``WEBSITE_METRICS_PORT``), never on the internal API.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Histogram, start_http_server
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from website_service.db_models import WebsiteOutbox

logger = logging.getLogger(__name__)
SERVICE = "website-service"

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
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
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


class OutboxCollector(Collector):
    """Website outbox backlog, read at scrape time."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def describe(self) -> list[Metric]:
        return []  # Never query PostgreSQL on registration.

    def collect(self) -> Iterator[Metric]:
        up = GaugeMetricFamily(
            "proofolio_metrics_source_up",
            "1 when the source was read in this scrape, 0 when it failed.",
            labels=["service", "source"],
        )
        try:
            with self.factory() as db:
                backlog, oldest = db.execute(
                    select(func.count(), func.min(WebsiteOutbox.created_at)).where(
                        WebsiteOutbox.sent_at.is_(None)
                    )
                ).one()
        except Exception:
            logger.warning(
                "Metrics source unavailable",
                exc_info=True,
                extra={"event": "metrics.source_failed", "outcome": "database"},
            )
            up.add_metric([SERVICE, "database"], 0)
            yield up
            return
        up.add_metric([SERVICE, "database"], 1)
        count = GaugeMetricFamily(
            "proofolio_outbox_backlog", "Outbox rows not yet sent.", labels=["service"]
        )
        count.add_metric([SERVICE], backlog)
        age = GaugeMetricFamily(
            "proofolio_outbox_oldest_age_seconds",
            "Age of the oldest unsent outbox row (0 when there is none).",
            labels=["service"],
        )
        if oldest is not None and oldest.tzinfo is None:
            oldest = oldest.replace(tzinfo=UTC)  # SQLite drops the zone.
        seconds = (datetime.now(UTC) - oldest).total_seconds() if oldest else 0.0
        age.add_metric([SERVICE], max(seconds, 0.0))
        yield count
        yield age
        yield up


def serve(port: int, factory: sessionmaker[Session]) -> Callable[[], None]:
    """Start the metrics endpoint in a daemon thread; returns a stop function."""
    collector = OutboxCollector(factory)
    REGISTRY.register(collector)
    server, _thread = start_http_server(port, registry=REGISTRY)
    logger.info("Metrics endpoint started", extra={"event": "metrics.started"})

    def stop() -> None:
        server.shutdown()
        REGISTRY.unregister(collector)

    return stop
