import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from proofolio_http_auth import sign_request
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from website_service.config import Settings
from website_service.main import create_app
from website_service.validation import validator

SECRET = "preview-test-secret"


@pytest.mark.parametrize(
    "scenario",
    [
        "missing_signature",
        "missing_timestamp",
        "invalid_signature",
        "non_ascii_signature",
        "tampered_path",
        "tampered_query",
        "tampered_body",
        "tampered_method",
        "expired",
        "future",
        "missing_actor",
        "tampered_actor",
    ],
)
def test_invalid_internal_credentials_are_rejected_before_accessing_the_db(scenario: str) -> None:
    app = create_app(
        Settings(
            database_url=PostgresDsn("postgresql://localhost/proofolio"),
            internal_service_secret=SecretStr(SECRET),
            sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/website-generation"),
            sqs_dlq_url_website_generation=AnyHttpUrl("http://localhost/website-generation-dlq"),
            sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/website-publishing"),
            sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/processing-results"),
        )
    )
    actor = str(uuid4())
    target = f"/internal/websites/{uuid4()}/preview"
    timestamp = int(time.time()) + {"expired": -120, "future": 120}.get(scenario, 0)
    headers = {
        "X-Service-Timestamp": str(timestamp),
        "X-Actor-User-Id": actor,
        "X-Request-Id": "internal-preview-test",
        "X-Service-Signature": sign_request(
            SECRET,
            "POST" if scenario == "tampered_method" else "GET",
            target,
            str(timestamp),
            b"",
            actor,
        ),
    }
    if scenario == "missing_signature":
        del headers["X-Service-Signature"]
    elif scenario == "missing_timestamp":
        del headers["X-Service-Timestamp"]
    elif scenario == "invalid_signature":
        headers["X-Service-Signature"] = "v1=invalid"
    elif scenario == "non_ascii_signature":
        headers["X-Service-Signature"] = "v1=ä"
    elif scenario == "missing_actor":
        del headers["X-Actor-User-Id"]
    elif scenario == "tampered_actor":
        headers["X-Actor-User-Id"] = str(uuid4())
    elif scenario == "tampered_path":
        target = f"/internal/websites/{uuid4()}/preview"
    elif scenario == "tampered_query":
        target += "?extra=1"
    body = b"changed" if scenario == "tampered_body" else b""

    # No lifespan or session factory is installed. A database access would fail this test.
    response = TestClient(app).request(
        "GET",
        target,
        headers=[(key.encode("ascii"), val.encode("latin-1")) for key, val in headers.items()],
        content=body,
    )
    assert response.status_code == 401
    assert response.headers["X-Request-Id"] == "internal-preview-test"
    assert response.json() == {
        "error": {
            "code": "UNAUTHENTICATED",
            "message": "Unauthorized",
            "requestId": "internal-preview-test",
        }
    }
    validator("http/error-response").validate(response.json())
