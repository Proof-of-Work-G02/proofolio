"""Configuration from environment variables (names match ``.env.example``)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class S3Config:
    endpoint_url: str | None = None  # RustFS/MinIO locally, None on AWS
    region: str = "eu-central-1"
    access_key_id: str | None = None
    secret_access_key: str | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> S3Config:
        e = os.environ if env is None else env
        return cls(
            endpoint_url=e.get("AWS_ENDPOINT_URL_S3") or None,
            region=e.get("AWS_REGION", "eu-central-1"),
            access_key_id=e.get("S3_ACCESS_KEY_ID") or None,
            secret_access_key=e.get("S3_SECRET_ACCESS_KEY") or None,
        )


@dataclass(frozen=True)
class WorkerConfig:
    queue_url: str
    service_name: str
    results_bucket: str = "extraction-results"
    sqs_endpoint_url: str | None = None  # ElasticMQ locally, None on AWS
    region: str = "eu-central-1"
    wait_time_seconds: int = 20  # SQS long poll
    max_messages: int = 5  # SQS batch size (1..10)
    visibility_timeout_seconds: int = 300  # extended by the heartbeat while a task runs
    heartbeat_interval_seconds: float | None = None  # default: a third of the timeout
    s3: S3Config = S3Config()

    @property
    def heartbeat_seconds(self) -> float:
        if self.heartbeat_interval_seconds is not None:
            return self.heartbeat_interval_seconds
        return self.visibility_timeout_seconds / 3

    @classmethod
    def from_env(
        cls,
        queue_url: str,
        service_name: str,
        env: Mapping[str, str] | None = None,
        **overrides: object,
    ) -> WorkerConfig:
        """Build from the environment. ``queue_url`` comes from the service
        (e.g. ``os.environ["SQS_QUEUE_URL_CV_EXTRACTION"]``)."""
        e = os.environ if env is None else env
        values: dict[str, object] = {
            "queue_url": queue_url,
            "service_name": service_name,
            "results_bucket": e.get("S3_BUCKET_EXTRACTION_RESULTS", "extraction-results"),
            "sqs_endpoint_url": e.get("AWS_ENDPOINT_URL_SQS") or None,
            "region": e.get("AWS_REGION", "eu-central-1"),
            "s3": S3Config.from_env(e),
        }
        values.update(overrides)
        return cls(**values)  # type: ignore[arg-type]
