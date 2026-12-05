"""SqsPublisher (AI-11): valid JSON out, send failures are transient."""

from __future__ import annotations

import json
from typing import Any

import pytest

from proofolio_contracts.models import ProcessingCompleted
from proofolio_worker import SqsPublisher, TransientError, new_event_fields


class RecordingSQS:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = fail

    def send_message(self, **kwargs: Any) -> None:
        if self.fail:
            raise ConnectionError("queue down")
        self.sent.append(kwargs)


def completed() -> ProcessingCompleted:
    return ProcessingCompleted(
        **new_event_fields(),
        event="processing.completed",
        jobId="job-1",
        taskId="task-1",
        sourceType="CV",
        status="COMPLETED",
        resultS3Key="job-1/task-1/cv.json",
    )


def test_publishes_the_event_as_json() -> None:
    sqs = RecordingSQS()
    SqsPublisher(sqs=sqs).publish("http://q/processing-results", completed())
    assert sqs.sent[0]["QueueUrl"] == "http://q/processing-results"
    body = json.loads(sqs.sent[0]["MessageBody"])
    assert body["event"] == "processing.completed"
    assert body["occurredAt"].endswith("Z")
    assert "attempt" not in body  # unset optional fields are left out


def test_send_failure_is_transient() -> None:
    with pytest.raises(TransientError):
        SqsPublisher(sqs=RecordingSQS(fail=True)).publish("http://q", completed())
