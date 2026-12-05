"""Small S3 wrapper: JSON get/put, put with a content type, existence check."""

from __future__ import annotations

import json
from typing import Any, Protocol

import boto3
from botocore.client import BaseClient
from botocore.config import Config
from botocore.exceptions import ClientError

from proofolio_worker.config import S3Config


class ObjectNotFound(KeyError):
    """The object does not exist (S3 ``NoSuchKey``)."""


class ObjectStore(Protocol):
    """What the worker needs from storage. Tests use an in-memory fake."""

    def exists(self, bucket: str, key: str) -> bool: ...
    def get_json(self, bucket: str, key: str) -> Any: ...
    def get_bytes(self, bucket: str, key: str) -> bytes: ...
    def put_json(self, bucket: str, key: str, data: Any) -> None: ...
    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> None: ...


class S3Client:
    def __init__(self, config: S3Config | None = None, client: BaseClient | None = None) -> None:
        cfg = config or S3Config.from_env()
        self._client: Any = client or boto3.client(
            "s3",
            endpoint_url=cfg.endpoint_url,
            region_name=cfg.region,
            aws_access_key_id=cfg.access_key_id,
            aws_secret_access_key=cfg.secret_access_key,
            # Path-style addressing is what RustFS/MinIO need; it also works on AWS.
            config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}),
        )

    def exists(self, bucket: str, key: str) -> bool:
        try:
            self._client.head_object(Bucket=bucket, Key=key)
        except ClientError as err:
            if err.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise
        return True

    def get_json(self, bucket: str, key: str) -> Any:
        obj = self._client.get_object(Bucket=bucket, Key=key)
        return json.loads(obj["Body"].read())

    def get_bytes(self, bucket: str, key: str) -> bytes:
        """Raw object content. Raises ``ObjectNotFound`` if the key does not exist."""
        try:
            obj = self._client.get_object(Bucket=bucket, Key=key)
        except ClientError as err:
            if err.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
                raise ObjectNotFound(key) from None
            raise
        data: bytes = obj["Body"].read()
        return data

    def put_json(self, bucket: str, key: str, data: Any) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.put_object(bucket, key, body, "application/json")

    def put_object(self, bucket: str, key: str, body: bytes, content_type: str) -> None:
        self._client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type)
