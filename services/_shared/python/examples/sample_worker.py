"""Sample worker for the local stack (AI-7 "done when" check).

    python scripts/dev.py up
    python services/_shared/python/examples/sample_worker.py send            # a valid message
    python services/_shared/python/examples/sample_worker.py send --bad      # a poison message
    python services/_shared/python/examples/sample_worker.py run             # SIGTERM stops it

A valid message is processed once and its result lands in the `extraction-results` bucket.
A bad message is never acknowledged and reaches `cv-extraction-dlq` after 3 receives.
Reads .env, then .env.example, from the repository root.
"""

from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import boto3

from proofolio_contracts.models import CvExtractRequested
from proofolio_worker import Handler, Result, Worker, WorkerConfig, configure_logging


def load_env() -> None:
    root = Path(__file__).resolve().parents[4]
    path = root / ".env" if (root / ".env").exists() else root / ".env.example"
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


class SampleHandler(Handler[CvExtractRequested]):
    event_models = (CvExtractRequested,)

    def result_key(self, event: CvExtractRequested) -> str:
        return f"{event.jobId}/{event.taskId}/cv.json"

    def handle(self, event: CvExtractRequested) -> Result:
        return Result(self.result_key(event), {"taskId": event.taskId, "note": "sample result"})


def main() -> None:
    load_env()
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["send", "run"])
    parser.add_argument("--bad", action="store_true", help="send a poison message")
    args = parser.parse_args()
    queue_url = os.environ["SQS_QUEUE_URL_CV_EXTRACTION"]
    config = WorkerConfig.from_env(queue_url, "sample-worker")

    if args.command == "send":
        sqs = boto3.client("sqs", endpoint_url=config.sqs_endpoint_url, region_name=config.region)
        body = (
            "{not json"
            if args.bad
            else json.dumps(
                {
                    "schemaVersion": 1,
                    "eventId": str(uuid.uuid4()),
                    "event": "cv.extract.requested",
                    "occurredAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "jobId": "job-sample",
                    "taskId": f"task-{uuid.uuid4().hex[:8]}",
                    "userId": "user-sample",
                    "cvS3Key": "user-sample/job-sample/cv.pdf",
                }
            )
        )
        sqs.send_message(QueueUrl=queue_url, MessageBody=body)
        print("sent", "poison message" if args.bad else "valid message")
        return

    configure_logging("sample-worker", os.environ.get("LOG_LEVEL", "INFO"))
    Worker(config, SampleHandler()).run()


if __name__ == "__main__":
    main()
