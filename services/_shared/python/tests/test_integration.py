"""Integration test against the local Compose stack (ElasticMQ + RustFS).

Run: `python scripts/dev.py up`, then `python scripts/dev.py worker-integration`.
Hand-made messages are put on the queue (BE-12 will send the real ones).
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

import boto3
import pytest

from proofolio_worker import Worker, WorkerConfig
from tests.fakes import EchoHandler, cv_body

pytestmark = pytest.mark.integration

SQS_URL = os.environ.get("AWS_ENDPOINT_URL_SQS", "http://localhost:9324")
QUEUE = f"{SQS_URL}/000000000000/cv-extraction"
DLQ = f"{SQS_URL}/000000000000/cv-extraction-dlq"


@pytest.fixture
def sqs() -> Any:
    client = boto3.client(
        "sqs",
        endpoint_url=SQS_URL,
        region_name="eu-central-1",
        aws_access_key_id="local",
        aws_secret_access_key="local",
    )
    try:
        client.get_queue_attributes(QueueUrl=QUEUE)
    except Exception as err:
        pytest.skip(f"local stack is not running: {err}")
    for url in (QUEUE, DLQ):
        client.purge_queue(QueueUrl=url)
    return client


def make_worker(handler: EchoHandler, **cfg: Any) -> Worker:
    from proofolio_worker import S3Config

    config = WorkerConfig(
        queue_url=QUEUE,
        service_name="integration",
        sqs_endpoint_url=SQS_URL,
        wait_time_seconds=1,
        s3=S3Config(
            endpoint_url=os.environ.get("AWS_ENDPOINT_URL_S3", "http://localhost:9000"),
            access_key_id=os.environ.get("S3_ACCESS_KEY_ID", "proofolio"),
            secret_access_key=os.environ.get("S3_SECRET_ACCESS_KEY", "proofolio-secret"),
        ),
        **cfg,
    )
    worker = Worker(
        config,
        handler,
        sqs=boto3.client(
            "sqs",
            endpoint_url=SQS_URL,
            region_name="eu-central-1",
            aws_access_key_id="local",
            aws_secret_access_key="local",
        ),
    )
    return worker


def depth(sqs: Any, url: str) -> int:
    attrs = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["All"])["Attributes"]
    return int(attrs["ApproximateNumberOfMessages"]) + int(
        attrs["ApproximateNumberOfMessagesNotVisible"]
    )


def test_message_is_processed_once_and_duplicate_is_skipped(sqs: Any) -> None:
    task = f"task-{uuid.uuid4().hex[:8]}"
    handler = EchoHandler()
    worker = make_worker(handler)
    sqs.send_message(QueueUrl=QUEUE, MessageBody=cv_body(taskId=task))
    sqs.send_message(QueueUrl=QUEUE, MessageBody=cv_body(taskId=task))  # duplicate task
    for _ in range(5):
        worker.poll_once()
        if depth(sqs, QUEUE) == 0:
            break
    assert handler.calls == 1
    assert worker.store.get_json("extraction-results", f"job-456/{task}/cv.json") == {
        "taskId": task
    }
    assert depth(sqs, QUEUE) == 0


def test_poison_message_ends_up_in_the_dead_letter_queue(sqs: Any) -> None:
    handler = EchoHandler()
    worker = make_worker(handler, visibility_timeout_seconds=1)
    sqs.send_message(QueueUrl=QUEUE, MessageBody="{not json")
    sqs.send_message(QueueUrl=QUEUE, MessageBody=cv_body(schemaVersion=99))
    deadline = time.time() + 40
    while depth(sqs, DLQ) < 2 and time.time() < deadline:
        worker.poll_once()  # each receive counts; 3 receives -> DLQ
        time.sleep(1.1)
    assert depth(sqs, DLQ) == 2
    assert handler.calls == 0
    assert depth(sqs, QUEUE) == 0
