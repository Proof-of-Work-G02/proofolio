"""Fakes for the LinkedIn extraction tests: storage, queue, publisher. No network."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from proofolio_contracts.models import ProcessingCompleted, ProcessingFailed
from proofolio_llm import FakeLLMClient
from proofolio_worker import ObjectNotFound, TransientError, Worker, WorkerConfig
from pydantic import BaseModel

from linkedin_extraction import LinkedInExtractionHandler, LinkedInExtractor, LinkedInServiceConfig

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
SUCCESS = [c for c in MANIFEST["linkedin"] if c["outcome"] == "SUCCESS"]
UPLOADS = "portfolio-uploads"
RESULTS = "extraction-results"
RESULTS_QUEUE = "http://queue/processing-results"


class FakeStore:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], Any] = {}

    def exists(self, bucket: str, key: str) -> bool:
        return (bucket, key) in self.objects

    def get_json(self, bucket: str, key: str) -> Any:
        return self.objects[(bucket, key)]

    def get_bytes(self, bucket: str, key: str) -> bytes:
        try:
            value = self.objects[(bucket, key)]
        except KeyError:
            raise ObjectNotFound(key) from None
        assert isinstance(value, bytes)
        return value

    def put_json(self, bucket: str, key: str, data: Any) -> None:
        self.objects[(bucket, key)] = data

    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> None:
        self.objects[(bucket, key)] = body


class FakeSQS:
    def __init__(self) -> None:
        self.deleted: list[str] = []

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        self.deleted.append(ReceiptHandle)


class FakePublisher:
    def __init__(self, fail: bool = False) -> None:
        self.events: list[tuple[str, BaseModel]] = []
        self.fail = fail

    def publish(self, queue_url: str, event: BaseModel) -> None:
        if self.fail:
            raise TransientError("queue down")
        self.events.append((queue_url, event))

    @property
    def completed(self) -> list[ProcessingCompleted]:
        return [e for _, e in self.events if isinstance(e, ProcessingCompleted)]

    @property
    def failed(self) -> list[ProcessingFailed]:
        return [e for _, e in self.events if isinstance(e, ProcessingFailed)]


def expected_profile(case: dict[str, Any]) -> dict[str, Any]:
    data = json.loads((FIXTURES / case["expected"]).read_text(encoding="utf-8"))
    profile: dict[str, Any] = data["profile"]
    return profile


def message(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schemaVersion": 1,
        "eventId": str(uuid.uuid4()),
        "event": "linkedin.extract.requested",
        "occurredAt": "2026-12-05T10:00:00Z",
        "jobId": "job-1",
        "taskId": "task-1",
        "userId": "user-1",
        "linkedinS3Key": "user-1/job-1/linkedin-profile.pdf",
        "attempt": 2,
    }
    body.update(overrides)
    return {"MessageId": "m", "ReceiptHandle": f"rh-{body['eventId']}", "Body": json.dumps(body)}


class Rig:
    """A worker wired to fakes. ``llm`` answers with whatever the test queues."""

    def __init__(self, *, publisher: FakePublisher | None = None) -> None:
        self.llm = FakeLLMClient()
        self.store = FakeStore()
        self.sqs = FakeSQS()
        self.publisher = publisher or FakePublisher()
        self.handler = LinkedInExtractionHandler(
            LinkedInExtractor(self.llm),
            self.store,
            self.publisher,
            LinkedInServiceConfig(UPLOADS, RESULTS_QUEUE),
        )
        self.worker = Worker(
            WorkerConfig(queue_url="q", service_name="linkedin-extraction", results_bucket=RESULTS),
            self.handler,
            sqs=self.sqs,
            store=self.store,
        )

    def upload(self, data: bytes, key: str = "user-1/job-1/linkedin-profile.pdf") -> None:
        self.store.objects[(UPLOADS, key)] = data

    def run(self, **overrides: Any) -> str:
        return self.worker.process_message(message(**overrides))
