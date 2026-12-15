"""BE-23: correlation ids in logs, metrics and the metrics endpoint."""

import json
import logging
import socket
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from prometheus_client import generate_latest
from sqlalchemy.orm import Session, sessionmaker
from test_results import FakeSqs, factory, make_job

from core_backend import metrics
from core_backend.config import Settings
from core_backend.db_models import CoreOutbox, Job
from core_backend.logging import JsonFormatter, log_context, message_ids
from core_backend.main import _outbox_sent, _queues
from core_backend.metrics import REGISTRY, SourcesCollector, database_metrics
from core_backend.results import Outcome, ResultsConsumer
from core_backend.watchdog import _log

__all__ = ["factory"]  # shared fixture


def sample(name: str, **labels: str) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def formatted(record: logging.LogRecord) -> dict[str, Any]:
    log: dict[str, Any] = json.loads(JsonFormatter().format(record))
    return log


class JsonLines(logging.Handler):
    """Formats each record when it is written, as the service's handler does."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter())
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


def test_log_context_adds_ids_to_every_line_and_extra_wins() -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 0, "m", (), None)
    record.__dict__["taskId"] = "task-from-extra"
    with log_context(jobId="job-1", taskId="task-from-context", websiteId=None):
        with log_context(eventId="event-1"):
            log = formatted(record)
    assert log["jobId"] == "job-1"
    assert log["eventId"] == "event-1"
    assert log["taskId"] == "task-from-extra"
    assert "websiteId" not in log
    assert "jobId" not in formatted(record)  # The context ends with the block.


def test_message_ids_reads_only_string_ids() -> None:
    body = json.dumps(
        {
            "event": "processing.completed",
            "eventId": "e-1",
            "jobId": "j-1",
            "taskId": 7,
            "userId": "never logged",
            "result": {"name": "personal data"},
        }
    )
    assert message_ids(body) == {
        "eventId": "e-1",
        "jobId": "j-1",
        "eventType": "processing.completed",
    }
    assert message_ids("not json") == {}
    assert message_ids("[1, 2]") == {}
    assert message_ids("[" * 100_000) == {}


def test_http_log_line_and_metric_carry_the_route(
    client: TestClient, logs: JsonLines
) -> None:
    labels = {
        "service": "core-backend",
        "method": "GET",
        "route": "/api/jobs/{job_id}",
        "status": "401",
    }
    before = sample("proofolio_http_requests_total", **labels)
    response = client.get("/api/jobs/job-abc", headers={"X-Request-Id": "req-1"})
    assert response.status_code == 401
    (log,) = [line for line in logs.lines if line.get("event") == "http.response"]
    assert log["jobId"] == "job-abc"
    assert log["requestId"] == "req-1"
    assert log["statusCode"] == 401
    assert sample("proofolio_http_requests_total", **labels) == before + 1

    client.get("/does-not-exist")
    assert sample(
        "proofolio_http_requests_total",
        service="core-backend",
        method="GET",
        route="unmatched",
        status="404",
    )


class Handler:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail

    def handle(self, body: str) -> Outcome:
        logging.getLogger("core_backend.results").info("inside the handler")
        if self.fail:
            raise RuntimeError("database down")
        return Outcome.APPLIED


@pytest.mark.parametrize(("fail", "outcome"), [(False, "deleted"), (True, "kept")])
def test_results_consumer_logs_the_message_ids_and_times_it(
    logs: JsonLines, fail: bool, outcome: str
) -> None:
    job_id, task_id = str(uuid4()), str(uuid4())
    body = json.dumps(
        {"event": "processing.completed", "jobId": job_id, "taskId": task_id}
    )
    message = {"MessageId": "m-1", "ReceiptHandle": "r-1", "Body": body}
    labels = {
        "service": "core-backend",
        "consumer": "processing-results",
        "outcome": outcome,
    }
    before = sample("proofolio_consumer_processing_seconds_count", **labels)
    consumer = ResultsConsumer(FakeSqs([]), "queue", Handler(fail))  # type: ignore[arg-type]
    assert consumer.process(message) is not fail
    logged = logs.lines
    assert len(logged) == 2
    for line in logged:
        assert line["jobId"] == job_id
        assert line["taskId"] == task_id
        assert line["eventType"] == "processing.completed"
    assert sample("proofolio_consumer_processing_seconds_count", **labels) == before + 1


def test_outbox_sent_logs_the_event_ids(logs: JsonLines) -> None:
    job_id, event_id = str(uuid4()), str(uuid4())
    row = CoreOutbox(
        queue="website-generation",
        event_type="profile.ready",
        payload={"event": "profile.ready", "eventId": event_id, "jobId": job_id},
    )
    _outbox_sent(None, row)  # type: ignore[arg-type]  # profile.ready needs no db
    (log,) = logs.lines
    assert (log["event"], log["jobId"], log["eventId"]) == (
        "outbox.sent",
        job_id,
        event_id,
    )
    assert (log["eventType"], log["queue"]) == ("profile.ready", "website-generation")


def test_watchdog_timeouts_are_counted() -> None:
    before = sample("proofolio_watchdog_timeouts_total", status="GENERATING")
    _log(uuid4(), "GENERATING", None)
    assert (
        sample("proofolio_watchdog_timeouts_total", status="GENERATING") == before + 1
    )


def test_database_metrics(factory: sessionmaker[Session]) -> None:
    make_job(factory, status="PUBLISHED")
    make_job(factory, status="PUBLISHED")
    failed, _ = make_job(factory, status="FAILED")
    old = datetime.now(UTC) - timedelta(minutes=10)
    with factory.begin() as db:
        db.get(Job, failed).failed_stage = "CV_EXTRACTION"  # type: ignore[union-attr]
        db.get(Job, failed).error_code = "TIMEOUT"  # type: ignore[union-attr]
        db.add(CoreOutbox(queue="q", event_type="e", payload={}, created_at=old))
        db.add(
            CoreOutbox(queue="q", event_type="e", payload={}, sent_at=datetime.now(UTC))
        )
    values = {
        (family.name, tuple(sorted(s.labels.items()))): s.value
        for family in database_metrics(factory)
        for s in family.samples
    }
    assert values[("proofolio_jobs", (("status", "PUBLISHED"),))] == 2
    assert values[("proofolio_jobs", (("status", "FAILED"),))] == 1
    key = (("error_code", "TIMEOUT"), ("failed_stage", "CV_EXTRACTION"))
    assert values[("proofolio_failed_jobs", key)] == 1
    service = (("service", "core-backend"),)
    assert values[("proofolio_outbox_backlog", service)] == 1
    assert 590 < values[("proofolio_outbox_oldest_age_seconds", service)] < 700


def test_a_failing_source_is_reported_not_raised() -> None:
    def broken() -> list[Any]:
        raise RuntimeError("sqs down")

    registry_text = SourcesCollector({"sqs": broken}).collect()
    (up,) = list(registry_text)
    assert [(s.labels["source"], s.value) for s in up.samples] == [("sqs", 0)]


class FakeQueues:
    def get_queue_attributes(self, **kwargs: Any) -> dict[str, Any]:
        visible = "2" if kwargs["QueueUrl"].endswith("-dlq") else "0"
        return {
            "Attributes": {
                "ApproximateNumberOfMessages": visible,
                "ApproximateNumberOfMessagesNotVisible": "1",
                "ApproximateNumberOfMessagesDelayed": "0",
            }
        }


def test_queues_cover_every_queue_and_dlq(settings: Settings) -> None:
    queues = _queues(settings)
    assert len(queues) == 12
    assert queues["website-publishing-dlq"] == str(
        settings.sqs_dlq_url_website_publishing
    )


def test_metrics_endpoint_serves_everything(
    settings: Settings,
    factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    make_job(factory, status="PREVIEW_READY")
    # In-memory SQLite lives in this thread; the endpoint reads from its own.
    snapshot = database_metrics(factory)
    monkeypatch.setattr(metrics, "database_metrics", lambda _factory: snapshot)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    stop = metrics.serve(port, factory, FakeQueues(), _queues(settings))
    try:
        text = httpx.get(f"http://127.0.0.1:{port}/metrics").text
    finally:
        stop()
    assert 'proofolio_jobs{status="PREVIEW_READY"} 1.0' in text
    assert (
        'proofolio_sqs_messages{queue="cv-extraction-dlq",state="visible"} 2.0' in text
    )
    assert 'proofolio_outbox_backlog{service="core-backend"} 0.0' in text
    assert (
        'proofolio_metrics_source_up{service="core-backend",source="sqs"} 1.0' in text
    )
    assert "proofolio_http_requests_total" in generate_latest(REGISTRY).decode()
