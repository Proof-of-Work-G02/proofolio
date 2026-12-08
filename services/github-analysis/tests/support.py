"""A transport that replays recorded GitHub responses. No network."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from proofolio_contracts.models import ProcessingCompleted, ProcessingFailed
from proofolio_llm import FakeLLMClient
from proofolio_worker import ObjectNotFound, TransientError, Worker, WorkerConfig
from pydantic import BaseModel

from github_analysis import (
    GitHubAnalysisHandler,
    GitHubAnalyzer,
    GitHubClient,
    GitHubConfig,
    GitHubServiceConfig,
    HttpResponse,
)

RECORDED = Path(__file__).parent / "recorded"
TOKEN = "ghp_test_token_value_123"


class RecordedTransport:
    def __init__(self, recorded: dict[str, Any]) -> None:
        self.recorded = recorded
        self.calls: list[tuple[str, dict[str, str]]] = []

    @classmethod
    def load(cls, name: str = "example-user") -> RecordedTransport:
        return cls(json.loads((RECORDED / f"{name}.json").read_text(encoding="utf-8")))

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        path = url.removeprefix("https://api.github.com")
        self.calls.append((path, dict(headers)))
        entry = self.recorded.get(path)
        if entry is None:
            return HttpResponse(404, {}, b'{"message": "Not Found"}')
        return HttpResponse(entry["status"], entry["headers"], json.dumps(entry["body"]).encode())


def config(**overrides: Any) -> GitHubConfig:
    return GitHubConfig(token=TOKEN, **overrides)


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


def message(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schemaVersion": 1,
        "eventId": str(uuid.uuid4()),
        "event": "github.analyze.requested",
        "occurredAt": "2026-12-08T10:00:00Z",
        "jobId": "job-1",
        "taskId": "task-1",
        "userId": "user-1",
        "githubUsername": "example-user",
        "attempt": 2,
    }
    body.update(overrides)
    return {"MessageId": "m", "ReceiptHandle": f"rh-{body['eventId']}", "Body": json.dumps(body)}


def summaries(*names: str) -> dict[str, Any]:
    """What a well-behaved model answers for the named repositories."""
    return {
        "repositories": [
            {"name": n, "projectSummary": f"Summary of {n}.", "features": ["Feature one"]}
            for n in names
        ]
    }


class Rig:
    """A worker wired to fakes and the recorded GitHub transport."""

    def __init__(
        self,
        *,
        transport: Any = None,
        publisher: FakePublisher | None = None,
        sleeps: list[float] | None = None,
    ) -> None:
        self.llm = FakeLLMClient()
        self.store = FakeStore()
        self.sqs = FakeSQS()
        self.publisher = publisher or FakePublisher()
        self.transport = transport or RecordedTransport.load()
        self.sleeps = sleeps if sleeps is not None else []
        self.handler = GitHubAnalysisHandler(
            GitHubClient(config(cache_ttl_seconds=0), self.transport),
            GitHubAnalyzer(self.llm),
            self.publisher,
            GitHubServiceConfig(RESULTS_QUEUE),
            sleep=self.sleeps.append,
            jitter=lambda: 0.5,
        )
        self.worker = Worker(
            WorkerConfig(queue_url="q", service_name="github-analysis", results_bucket=RESULTS),
            self.handler,
            sqs=self.sqs,
            store=self.store,
        )

    def run(self, **overrides: Any) -> str:
        return self.worker.process_message(message(**overrides))
