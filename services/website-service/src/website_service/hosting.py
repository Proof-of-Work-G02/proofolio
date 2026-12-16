"""Private S3 origin for the local Caddy hosting profile."""

import logging
import mimetypes
import os
import re
from typing import Any
from urllib.parse import unquote_to_bytes

import boto3
import uvicorn
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from botocore.response import StreamingBody
from proofolio_contracts.models import PublishRequest
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from website_service.slugs import RESERVED_SLUGS

logger = logging.getLogger(__name__)
DOMAIN = ".localtest.me"
INDEX = "index.html"
ASSET_PATH = re.compile(rb"[A-Za-z0-9._/-]*")
ENCODED_SEPARATOR = re.compile(rb"%2f", re.IGNORECASE)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
}
ERROR_HEADERS = {**SECURITY_HEADERS, "Cache-Control": "no-store"}
NOT_FOUND = """<!doctype html>
<html lang="en"><meta charset="utf-8"><title>Portfolio not found</title>
<main><h1>Portfolio not found</h1>
<p>Check the address or ask the owner if their portfolio has been published.</p></main>
</html>"""


def hostname_slug(authority: str) -> str | None:
    host, separator, port = authority.partition(":")
    if separator and not (port.isascii() and len(port) <= 5 and port.isdecimal()):
        return None
    if separator and not 1 <= int(port) <= 65535:
        return None
    if not host.endswith(DOMAIN):
        return None
    slug = host.removesuffix(DOMAIN)
    if slug in RESERVED_SLUGS:
        return None
    try:
        return PublishRequest(slug=slug).slug
    except ValidationError:
        return None


def object_path(raw_path: bytes) -> str | None:
    if not raw_path.startswith(b"/") or ENCODED_SEPARATOR.search(raw_path):
        return None
    path = unquote_to_bytes(raw_path)
    # Match the publisher's ASCII paths. This also rejects backslashes, controls,
    # double encoding (a remaining "%"), and any attempt to normalize dot segments.
    if (
        not ASSET_PATH.fullmatch(path)
        or b"//" in path
        or any(part in {b".", b".."} for part in path.split(b"/"))
    ):
        return None
    relative = path[1:].decode("ascii")
    return relative + INDEX if path.endswith(b"/") else relative


class ObjectResponse(StreamingResponse):
    def __init__(self, body: StreamingBody, headers: dict[str, str]) -> None:
        self.object_body = body
        super().__init__(body.iter_chunks(64 * 1024), headers=headers)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.object_body.close()


def create_origin(s3: Any, bucket: str) -> Starlette:
    def serve(request: Request) -> Response:
        host = request.headers.getlist("host")
        raw_path = request.scope.get("raw_path", b"")
        if host == ["127.0.0.1:8080"] and raw_path == b"/healthz":
            return PlainTextResponse("ok")
        slug = hostname_slug(host[0]) if len(host) == 1 else None
        if slug is None:
            return PlainTextResponse("Not found", 404, headers=ERROR_HEADERS)
        path = object_path(raw_path)
        if path is None:
            return PlainTextResponse("Invalid path", 400, headers=ERROR_HEADERS)

        # BE-21 writes the root index last. Assets uploaded earlier stay hidden.
        index = f"{slug}/{INDEX}"
        key = index
        try:
            if path != INDEX:
                s3.head_object(Bucket=bucket, Key=index)
                key = f"{slug}/{path}"
            operation = s3.head_object if request.method == "HEAD" else s3.get_object
            metadata = operation(Bucket=bucket, Key=key)
        except ClientError as error:
            code = error.response["Error"]["Code"]
            # S3 may return 403 for a missing key to readers without ListBucket.
            if code in {"403", "404", "AccessDenied", "NoSuchKey", "NotFound"}:
                if key == index:
                    return HTMLResponse(NOT_FOUND, 404, headers=ERROR_HEADERS)
                return PlainTextResponse("Asset not found", 404, headers=ERROR_HEADERS)
            logger.warning("Hosting object request failed (%s)", code)
            return PlainTextResponse(
                "Portfolio temporarily unavailable", 503, headers=ERROR_HEADERS
            )
        except BotoCoreError:
            logger.warning("Hosting could not reach object storage")
            return PlainTextResponse(
                "Portfolio temporarily unavailable", 503, headers=ERROR_HEADERS
            )

        content_type = metadata.get("ContentType")
        if not content_type or content_type == "application/octet-stream":
            content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        headers = {
            **SECURITY_HEADERS,
            "Content-Type": content_type,
            "Content-Length": str(metadata["ContentLength"]),
            # BE-21 can overwrite the same asset URLs when a slug is republished.
            "Cache-Control": "no-cache",
        }
        if request.method == "HEAD":
            return Response(headers=headers)
        return ObjectResponse(metadata["Body"], headers)

    return Starlette(routes=[Route("/{path:path}", serve, methods=["GET", "HEAD"])])


def main() -> None:
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
        region_name=os.environ.get("AWS_REGION", "eu-central-1"),
        aws_access_key_id=os.environ["HOSTING_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["HOSTING_S3_SECRET_ACCESS_KEY"],
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"total_max_attempts": 2},
            connect_timeout=2,
            read_timeout=5,
        ),
    )
    bucket = os.environ.get("S3_BUCKET_PUBLISHED_WEBSITES") or "published-websites"
    uvicorn.run(create_origin(s3, bucket), host="0.0.0.0", port=8080, proxy_headers=False)


if __name__ == "__main__":
    main()
