from uuid import UUID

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

CSRF = {"X-CSRF-Token": "csrf"}


def upstream(
    monkeypatch: pytest.MonkeyPatch, response: httpx.Response
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handle)),
    )
    return seen


def test_unpublish_and_delete_are_forwarded_signed(
    owner: tuple[TestClient, UUID], website: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = owner
    body = {"websiteId": str(website), "slug": "alex", "status": "PREVIEW_READY"}
    seen = upstream(monkeypatch, httpx.Response(200, json=body))
    response = client.post(f"/api/websites/{website}/unpublish", headers=CSRF)
    assert (response.status_code, response.json()) == (200, body)
    assert seen[0].url.path == f"/internal/websites/{website}/unpublish"
    assert "X-Service-Signature" in seen[0].headers

    seen = upstream(monkeypatch, httpx.Response(204))
    response = client.delete(f"/api/websites/{website}", headers=CSRF)
    assert response.status_code == 204
    assert (seen[0].method, seen[0].url.path) == (
        "DELETE",
        f"/internal/websites/{website}",
    )


@pytest.mark.parametrize(
    ("upstream_status", "upstream_code", "status"),
    [(409, "NOT_READY", 409), (404, "NOT_FOUND", 404), (500, "INTERNAL_ERROR", 503)],
)
def test_only_contract_errors_are_relayed(
    upstream_status: int,
    upstream_code: str,
    status: int,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = {"code": upstream_code, "requestId": "internal", "message": "No."}
    upstream(monkeypatch, httpx.Response(upstream_status, json={"error": error}))
    client, _ = owner
    for response in (
        client.post(f"/api/websites/{website}/unpublish", headers=CSRF),
        client.delete(f"/api/websites/{website}", headers=CSRF),
    ):
        assert response.status_code == status


@pytest.mark.parametrize(
    ("case", "status"), [("anonymous", 401), ("no_csrf", 403), ("stranger", 404)]
)
def test_rejected_requests_never_reach_the_website_service(
    case: str,
    status: int,
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen = upstream(monkeypatch, httpx.Response(204))
    client, _ = owner
    headers = CSRF
    if case == "anonymous":
        client = TestClient(auth_app)
    elif case == "stranger":
        client, _ = sign_in(auth_app, "stranger")
    else:
        headers = {}
    assert (
        client.post(f"/api/websites/{website}/unpublish", headers=headers).status_code
        == status
    )
    assert (
        client.delete(f"/api/websites/{website}", headers=headers).status_code == status
    )
    assert not seen
