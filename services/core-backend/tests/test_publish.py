from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_auth import auth_app as auth_app
from test_jobs import job_tables as job_tables
from test_jobs import owner as owner
from test_jobs import sign_in
from test_preview import website as website

from core_backend import preview
from core_backend.orchestration import _schema_validator


@pytest.mark.parametrize(
    ("case", "status", "code"),
    [
        ("anonymous", 401, "UNAUTHENTICATED"),
        ("missing_csrf", 403, "CSRF_INVALID"),
        ("wrong_csrf", 403, "CSRF_INVALID"),
        ("stranger", 404, "NOT_FOUND"),
        ("missing", 404, "NOT_FOUND"),
    ],
)
def test_rejected_publish_does_not_contact_website_service(
    case: str,
    status: int,
    code: str,
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_call() -> httpx.Client:
        pytest.fail("Unauthorized publish contacted the Website Service")

    client, _ = owner
    headers = {"X-CSRF-Token": "csrf"}
    if case == "anonymous":
        client = TestClient(auth_app)
    elif case == "stranger":
        client, _ = sign_in(auth_app, "stranger")
    elif case == "missing":
        website = uuid4()
    elif case == "missing_csrf":
        headers.clear()
    elif case == "wrong_csrf":
        headers["X-CSRF-Token"] = "wrong"
    monkeypatch.setattr(preview, "_website_client", unexpected_call)

    response = client.post(
        f"/api/websites/{website}/publish", json={"slug": "example"}, headers=headers
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    _schema_validator("http", "error-response").validate(response.json())


@pytest.mark.parametrize(
    ("upstream_status", "upstream_code", "status", "code"),
    [
        (409, "SLUG_TAKEN", 409, "SLUG_TAKEN"),
        (409, "SLUG_CONFLICT", 409, "SLUG_CONFLICT"),
        (409, "NOT_READY", 409, "NOT_READY"),
        (422, "VALIDATION_ERROR", 422, "VALIDATION_ERROR"),
        (401, "UNAUTHENTICATED", 503, "SERVICE_UNAVAILABLE"),
    ],
)
def test_publish_preserves_only_contract_errors(
    upstream_status: int,
    upstream_code: str,
    status: int,
    code: str,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = [{"field": "slug", "message": "This subdomain is reserved."}]
    error: dict[str, object] = {
        "code": upstream_code,
        "requestId": "internal",
        "message": "Upstream result.",
    }
    if upstream_status == 422:
        error["details"] = details

    def upstream(_: httpx.Request) -> httpx.Response:
        return httpx.Response(upstream_status, json={"error": error})

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = owner[0].post(
        f"/api/websites/{website}/publish",
        json={"slug": "example"},
        headers={"X-CSRF-Token": "csrf", "X-Request-Id": "public"},
    )
    assert response.status_code == status
    result = response.json()
    assert result["error"]["code"] == code
    assert result["error"]["requestId"] == "public"
    if status == 422:
        assert result["error"]["details"] == details
    if status == 503:
        assert "Upstream result" not in response.text
    _schema_validator("http", "error-response").validate(result)
