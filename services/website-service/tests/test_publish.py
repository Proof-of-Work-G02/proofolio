import json
import time
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from proofolio_http_auth import sign_request
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from website_service.config import Settings
from website_service.main import create_app
from website_service.validation import validator

SECRET = "publish-test-secret"


@pytest.fixture
def internal() -> TestClient:
    return TestClient(
        create_app(
            Settings(
                database_url=PostgresDsn("postgresql://localhost/proofolio"),
                internal_service_secret=SecretStr(SECRET),
                sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/generation"),
                sqs_dlq_url_website_generation=AnyHttpUrl("http://localhost/generation-dlq"),
                sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/publishing"),
                sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/results"),
            )
        )
    )


def signed_publish(
    internal: TestClient, body: bytes, *, credentials: str = "valid"
) -> tuple[int, dict[str, Any]]:
    route = f"/internal/websites/{uuid4()}/publish"
    actor = str(uuid4())
    timestamp = str(int(time.time()) - (120 if credentials == "expired" else 0))
    headers = {
        "X-Actor-User-Id": actor,
        "X-Service-Timestamp": timestamp,
        "X-Service-Signature": sign_request(SECRET, "POST", route, timestamp, body, actor),
    }
    if credentials == "missing":
        del headers["X-Service-Signature"]
    elif credentials == "actor_tampered":
        headers["X-Actor-User-Id"] = str(uuid4())
    elif credentials == "body_tampered":
        body = b'{"slug":"other"}'
    response = internal.post(route, content=body, headers=headers)
    return response.status_code, response.json()


@pytest.mark.parametrize(
    "slug",
    [
        "",
        "a" * 64,
        "-abc",
        "abc-",
        "ABC",
        "a_b",
        "a b",
        "a\n",
        "á",
        "www",
        "api",
        "admin",
        "app",
        "static",
        "cdn",
        "mail",
        "docs",
        "status",
        "login",
        "auth",
        "assets",
    ],
)
def test_invalid_or_reserved_slug_has_a_slug_detail(internal: TestClient, slug: str) -> None:
    status, body = signed_publish(internal, json.dumps({"slug": slug}).encode())
    assert status == 422
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["details"][0]["field"] == "slug"
    validator("http/error-response").validate(body)


@pytest.mark.parametrize("credentials", ["missing", "expired", "actor_tampered", "body_tampered"])
def test_internal_publish_requires_valid_credentials(
    internal: TestClient, credentials: str
) -> None:
    status, body = signed_publish(internal, b'{"slug":"example"}', credentials=credentials)
    assert status == 401
    assert body["error"]["code"] == "UNAUTHENTICATED"
