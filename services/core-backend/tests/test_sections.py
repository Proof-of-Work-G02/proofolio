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

PREVIEW = {
    "schemaVersion": 1,
    "websiteId": "",
    "profileId": "11111111-1111-4111-8111-111111111111",
    "templateId": "classic",
    "templateVersion": "1.0.0",
    "status": "PREVIEW_READY",
    "content": {
        "sections": [{"id": "about", "type": "ABOUT", "data": {"text": "New text."}}]
    },
}


@pytest.mark.parametrize(
    ("case", "status", "code"),
    [
        ("anonymous", 401, "UNAUTHENTICATED"),
        ("missing_csrf", 403, "CSRF_INVALID"),
        ("wrong_csrf", 403, "CSRF_INVALID"),
        ("stranger", 404, "NOT_FOUND"),
        ("missing", 404, "NOT_FOUND"),
        ("bad_section_id", 404, "NOT_FOUND"),
    ],
)
def test_rejected_edit_does_not_contact_website_service(
    case: str,
    status: int,
    code: str,
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_call() -> httpx.Client:
        pytest.fail("Rejected edit contacted the Website Service")

    client, _ = owner
    headers = {"X-CSRF-Token": "csrf"}
    section = "about"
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
    elif case == "bad_section_id":
        section = "About_Me"
    monkeypatch.setattr(preview, "_website_client", unexpected_call)

    response = client.put(
        f"/api/websites/{website}/sections/{section}",
        json={"data": {"text": "x"}},
        headers=headers,
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    _schema_validator("http", "error-response").validate(response.json())


def test_edit_forwards_the_signed_body_and_returns_the_updated_preview(
    owner: tuple[TestClient, UUID], website: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[httpx.Request] = []

    def upstream(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={**PREVIEW, "websiteId": str(website)})

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = owner[0].put(
        f"/api/websites/{website}/sections/about",
        json={"data": {"text": "New text."}, "baseData": {"text": "Old."}},
        headers={"X-CSRF-Token": "csrf"},
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["content"]["sections"][0]["data"] == {"text": "New text."}
    assert len(seen) == 1
    assert seen[0].method == "PUT"
    assert seen[0].url.path == f"/internal/websites/{website}/sections/about"
    assert seen[0].content == (
        b'{"data":{"text":"New text."},"baseData":{"text":"Old."}}'
    )
    assert "X-Service-Signature" in seen[0].headers


@pytest.mark.parametrize(
    ("upstream_status", "upstream_code", "status", "code"),
    [
        (404, "NOT_FOUND", 404, "NOT_FOUND"),
        (409, "NOT_READY", 409, "NOT_READY"),
        (409, "EDIT_CONFLICT", 409, "EDIT_CONFLICT"),
        (422, "VALIDATION_ERROR", 422, "VALIDATION_ERROR"),
        (409, "SLUG_TAKEN", 503, "SERVICE_UNAVAILABLE"),
        (401, "UNAUTHENTICATED", 503, "SERVICE_UNAVAILABLE"),
    ],
)
def test_edit_preserves_only_contract_errors(
    upstream_status: int,
    upstream_code: str,
    status: int,
    code: str,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = [{"field": "text", "message": "Too short."}]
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
    response = owner[0].put(
        f"/api/websites/{website}/sections/about",
        json={"data": {"text": ""}},
        headers={"X-CSRF-Token": "csrf", "X-Request-Id": "public"},
    )
    assert response.status_code == status
    result = response.json()
    assert result["error"]["code"] == code
    assert result["error"]["requestId"] == "public"
    if status == 422:
        assert result["error"]["details"] == details
    _schema_validator("http", "error-response").validate(result)


def test_edit_rejects_a_preview_for_another_website(
    owner: tuple[TestClient, UUID], website: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    def upstream(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={**PREVIEW, "websiteId": str(uuid4())})

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = owner[0].put(
        f"/api/websites/{website}/sections/about",
        json={"data": {"text": "x"}},
        headers={"X-CSRF-Token": "csrf"},
    )
    assert response.status_code == 503
