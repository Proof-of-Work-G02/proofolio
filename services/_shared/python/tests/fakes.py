"""In-memory stand-ins for SQS and S3 (unit tests only)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from proofolio_contracts.models import CvExtractRequested
from proofolio_worker import Handler, Result, extraction_result_key
from proofolio_worker.s3 import ObjectNotFound


class FakeSQS:
    def __init__(self, bodies: list[str] | None = None) -> None:
        self.queue: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.visibility_calls: list[tuple[str, int]] = []
        self.receive_count = 1
        for body in bodies or []:
            self.send(body)

    def send(self, body: str) -> None:
        mid = str(uuid.uuid4())
        self.queue.append({"MessageId": mid, "ReceiptHandle": f"rh-{mid}", "Body": body})

    def receive_message(self, **kwargs: Any) -> dict[str, Any]:
        batch, self.queue = (
            self.queue[: kwargs["MaxNumberOfMessages"]],
            self.queue[kwargs["MaxNumberOfMessages"] :],
        )
        self.last_receive = kwargs
        for i, m in enumerate(batch):
            m.setdefault("Attributes", {"ApproximateReceiveCount": str(self.receive_count)})
        return {"Messages": batch} if batch else {}

    def delete_message(self, *, QueueUrl: str, ReceiptHandle: str) -> None:  # noqa: N803
        self.deleted.append(ReceiptHandle)

    def change_message_visibility(
        self,
        *,
        QueueUrl: str,  # noqa: N803
        ReceiptHandle: str,  # noqa: N803
        VisibilityTimeout: int,  # noqa: N803
    ) -> None:
        self.visibility_calls.append((ReceiptHandle, VisibilityTimeout))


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


def cv_event(**overrides: Any) -> dict[str, Any]:
    event: dict[str, Any] = {
        "schemaVersion": 1,
        "eventId": str(uuid.uuid4()),
        "event": "cv.extract.requested",
        "occurredAt": "2026-11-17T14:30:00Z",
        "jobId": "job-456",
        "taskId": "task-789",
        "userId": "user-123",
        "cvS3Key": "user-123/job-456/cv.pdf",
        "attempt": 1,
    }
    event.update(overrides)
    return event


def cv_body(**overrides: Any) -> str:
    return json.dumps(cv_event(**overrides))


class EchoHandler(Handler[CvExtractRequested]):
    """Sample worker: 'extracts' by echoing the task id. Counts how often work runs."""

    event_models = (CvExtractRequested,)

    def __init__(self) -> None:
        self.calls = 0
        self.completed: list[tuple[str, bool]] = []
        self.failed: list[Exception] = []
        self.failed_attempts: list[int] = []

    def result_key(self, event: CvExtractRequested) -> str:
        return extraction_result_key(event.jobId, event.taskId, "cv.json", event.attempt)

    def handle(self, event: CvExtractRequested) -> Result:
        self.calls += 1
        return Result(self.result_key(event), {"taskId": event.taskId})

    def on_result(self, event: CvExtractRequested, result_key: str, *, reused: bool) -> None:
        self.completed.append((result_key, reused))

    def on_permanent_failure(
        self, event: CvExtractRequested, error: Exception, *, attempts: int = 1
    ) -> None:
        self.failed.append(error)
        self.failed_attempts.append(attempts)
