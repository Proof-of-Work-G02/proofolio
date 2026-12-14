import json
import logging
from uuid import UUID

from fastapi.testclient import TestClient
from proofolio_worker.logging import JsonFormatter
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from website_service.config import Settings
from website_service.main import create_app


def test_health_returns_request_ids_and_logs_the_response() -> None:
    settings = Settings(
        database_url=PostgresDsn("postgresql://localhost/proofolio"),
        internal_service_secret=SecretStr("local-test-secret"),
        sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/website-generation"),
        sqs_dlq_url_website_generation=AnyHttpUrl("http://localhost/website-generation-dlq"),
        sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/website-publishing"),
        sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/processing-results"),
    )
    records: list[dict[str, object]] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(json.loads(self.format(record)))

    logger = logging.getLogger("website_service.main")
    handler = Capture()
    handler.setFormatter(JsonFormatter("website-service"))
    logger.addHandler(handler)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        client = TestClient(create_app(settings))
        supplied = client.get("/health", headers={"X-Request-Id": "request-1"})
        generated = client.get("/health")
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)

    assert supplied.json() == {"status": "ok"}
    assert supplied.headers["X-Request-Id"] == "request-1"
    assert UUID(generated.headers["X-Request-Id"]).version == 4
    assert records[0]["service"] == "website-service"
    assert records[0]["requestId"] == "request-1"
    assert records[0]["statusCode"] == 200
    assert records[1]["requestId"] == generated.headers["X-Request-Id"]
