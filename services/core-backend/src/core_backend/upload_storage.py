from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, BinaryIO, Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Request

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

from core_backend.config import Settings


class UploadStorage(Protocol):
    def put(self, key: str, file: BinaryIO, content_type: str) -> None: ...
    def delete(self, key: str) -> None: ...


def _retry(operation: Callable[[], None]) -> None:
    for attempt in range(3):
        try:
            operation()
            return
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status < 500 and status not in {408, 429}:
                raise
            if attempt == 2:
                raise
        except BotoCoreError:
            if attempt == 2:
                raise
        time.sleep((2**attempt) * random.uniform(0.75, 1.25))


class S3UploadStorage:
    def __init__(self, client: S3Client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def put(self, key: str, file: BinaryIO, content_type: str) -> None:
        def write() -> None:
            file.seek(0)
            # Buckets are private (KAN-8); no ACL enables public access. Omitting
            # ACL also supports AWS buckets with BucketOwnerEnforced ownership.
            self.client.put_object(
                Bucket=self.bucket, Key=key, Body=file, ContentType=content_type
            )

        _retry(write)

    def delete(self, key: str) -> None:
        def remove() -> None:
            self.client.delete_object(Bucket=self.bucket, Key=key)

        _retry(remove)


def get_upload_storage(request: Request) -> UploadStorage:
    if not hasattr(request.app.state, "upload_storage"):
        settings: Settings = request.app.state.settings
        client = boto3.client(
            "s3",
            region_name=settings.aws_region,
            endpoint_url=str(settings.aws_endpoint_url_s3)
            if settings.aws_endpoint_url_s3
            else None,
            aws_access_key_id=settings.s3_access_key_id,
            aws_secret_access_key=(
                settings.s3_secret_access_key.get_secret_value()
                if settings.s3_secret_access_key
                else None
            ),
            config=Config(
                connect_timeout=5,
                read_timeout=10,
                retries={"total_max_attempts": 1},
                s3={"addressing_style": "path"},
            ),
        )
        request.app.state.upload_storage = S3UploadStorage(
            client, settings.s3_bucket_uploads
        )
    storage: UploadStorage = request.app.state.upload_storage
    return storage
