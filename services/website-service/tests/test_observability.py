"""BE-23: log fields shared with Core, request metrics and the metrics endpoint."""

from __future__ import annotations

import json
import logging
import socket
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from proofolio_worker.logging import JsonFormatter, log_context
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from website_service import metrics
from website_service.config import Settings
from website_service.db_models import WebsiteOutbox
from website_service.main import _outbox_sent, create_app
from website_service.metrics import REGISTRY, OutboxCollector
from website_service.publisher import PublishConsumer


class JsonLines(logging.Handler):
    """Formats each record when it is written, as the service's handler does."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter("website-service"))
        self.lines: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def logs() -> Iterator[JsonLines]:
    handler = JsonLines()
    root = logging.getLogger()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def settings() -> Settings:
    return Settings(
        database_url=PostgresDsn("postgresql://localhost/proofolio"),
        internal_service_secret=SecretStr("local-test-secret"),
        sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/website-generation"),
        sqs_dlq_url_website_generation=AnyHttpUrl("http://localhost/website-generation-dlq"),
        sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/website-publishing"),
        sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/processing-results"),
    )


def test_core_field_names_are_kept(logs: JsonLines) -> None:
    with log_context(jobId="job-1", profileId="profile-1"):
        logging.getLogger("t").info(
            "failed",
            extra={"stage": "WEBSITE_PUBLISHING", "attempts": 2, "receiveCount": 3, "queue": "q"},
        )
    (line,) = logs.lines
    assert line["jobId"] == "job-1"
    assert line["profileId"] == "profile-1"
    assert (line["stage"], line["attempts"], line["receiveCount"], line["queue"]) == (
        "WEBSITE_PUBLISHING",
        2,
        3,
        "q",
    )


def test_http_log_line_and_metric_carry_the_route(logs: JsonLines) -> None:
    website_id = str(uuid4())
    labels = {
        "service": "website-service",
        "method": "GET",
        "route": "/internal/websites/{websiteId}/preview",
        "status": "401",
    }
    before = sample("proofolio_http_requests_total", **labels)
    client = TestClient(create_app(settings()))
    response = client.get(
        f"/internal/websites/{website_id}/preview", headers={"X-Request-Id": "req-1"}
    )
    assert response.status_code == 401  # Not signed.
    (line,) = [line for line in logs.lines if line.get("event") == "http.response"]
    assert (line["websiteId"], line["requestId"]) == (website_id, "req-1")
    assert sample("proofolio_http_requests_total", **labels) == before + 1


def test_outbox_sent_logs_the_event_ids(logs: JsonLines) -> None:
    job_id, website_id = str(uuid4()), str(uuid4())
    row = WebsiteOutbox(
        queue="processing-results",
        event_type="website.published",
        payload={"event": "website.published", "jobId": job_id, "websiteId": website_id},
    )
    _outbox_sent(None, row)  # type: ignore[arg-type]
    (line,) = logs.lines
    assert (line["event"], line["eventType"]) == ("outbox.sent", "website.published")
    assert (line["jobId"], line["websiteId"]) == (job_id, website_id)


class FakeSqs:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def receive_message(self, **_kwargs: Any) -> dict[str, Any]:
        return {"Messages": [{"Body": "{}", "ReceiptHandle": "r", "MessageId": "m"}]}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        self.deleted.append(ReceiptHandle)


@pytest.mark.parametrize(("handled", "outcome"), [(True, "deleted"), (False, "kept")])
def test_publish_consumer_is_timed(
    monkeypatch: pytest.MonkeyPatch, handled: bool, outcome: str
) -> None:
    labels = {"service": "website-service", "consumer": "website-publishing", "outcome": outcome}
    before = sample("proofolio_consumer_processing_seconds_count", **labels)
    sqs = FakeSqs()
    consumer = PublishConsumer(None, sqs, "q", None, None, "localhost")  # type: ignore[arg-type]
    monkeypatch.setattr(consumer, "handle", lambda *_args: handled)
    assert consumer.run_once()
    assert sqs.deleted == (["r"] if handled else [])
    assert sample("proofolio_consumer_processing_seconds_count", **labels) == before + 1


class FakeFactory:
    """Stands in for sessionmaker: one query, one row."""

    def __init__(self, row: tuple[int, datetime | None] | None) -> None:
        self.row = row

    @contextmanager
    def __call__(self) -> Iterator[Any]:
        if self.row is None:
            raise RuntimeError("database down")
        row = self.row

        class Result:
            def one(self) -> tuple[int, datetime | None]:
                return row

        class Db:
            def execute(self, _query: Any) -> Result:
                return Result()

        yield Db()


def values(collector: OutboxCollector) -> dict[str, float]:
    return {s.name: s.value for family in collector.collect() for s in family.samples}


def test_outbox_backlog_and_failing_database() -> None:
    old = datetime.now(UTC) - timedelta(minutes=10)
    read = values(OutboxCollector(FakeFactory((4, old))))  # type: ignore[arg-type]
    assert read["proofolio_outbox_backlog"] == 4
    assert 590 < read["proofolio_outbox_oldest_age_seconds"] < 700
    assert read["proofolio_metrics_source_up"] == 1
    empty = values(OutboxCollector(FakeFactory((0, None))))  # type: ignore[arg-type]
    assert empty["proofolio_outbox_oldest_age_seconds"] == 0
    down = values(OutboxCollector(FakeFactory(None)))  # type: ignore[arg-type]
    assert down == {"proofolio_metrics_source_up": 0}


def test_metrics_endpoint() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    stop = metrics.serve(port, FakeFactory((2, None)))  # type: ignore[arg-type]
    try:
        text = httpx.get(f"http://127.0.0.1:{port}/metrics").text
    finally:
        stop()
    assert 'proofolio_outbox_backlog{service="website-service"} 2.0' in text
    assert "proofolio_consumer_processing_seconds" in text
