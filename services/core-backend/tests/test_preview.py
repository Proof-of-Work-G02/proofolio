import json
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from proofolio_http_auth import verify_request
from sqlalchemy import Table
from test_auth import auth_app as auth_app
from test_jobs import add_job, sign_in
from test_jobs import job_tables as job_tables
from test_jobs import owner as owner

from core_backend import preview
from core_backend.config import Settings
from core_backend.db_models import Profile
from core_backend.orchestration import _schema_validator

EXAMPLE = (
    Path(__file__).resolve().parents[3] / "contracts/examples/website-preview.json"
)


@pytest.fixture
def website(auth_app: FastAPI, owner: tuple[TestClient, UUID]) -> UUID:
    _, actor = owner
    job = add_job(auth_app, actor, status="GENERATING")
    website_id, profile_id = uuid4(), uuid4()
    factory = auth_app.state.session_factory
    engine = factory.kw["bind"]
    with engine.begin() as db:
        db.exec_driver_sql("ATTACH DATABASE ':memory:' AS website")
        cast(Table, Profile.__table__).create(db)
        preview.website_reference.create(db)
    with factory.begin() as db:
        db.add(Profile(id=profile_id, user_id=actor, job_id=UUID(job), profile_data={}))
        db.execute(
            preview.website_reference.insert().values(
                id=website_id, profile_id=profile_id, user_id=actor
            )
        )
    return website_id


def test_owner_gets_a_flat_preview_and_core_signs_the_session_actor(
    owner: tuple[TestClient, UUID],
    settings: Settings,
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, actor = owner
    example = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    example["websiteId"] = str(website)

    def upstream(request: httpx.Request) -> httpx.Response:
        path = f"/internal/websites/{website}/preview"
        assert str(request.url) == str(settings.website_service_url).rstrip("/") + path
        assert request.method == "GET"
        assert request.content == b""
        assert request.headers["X-Request-Id"] == "preview-test"
        assert request.headers["X-Actor-User-Id"] == str(actor)
        assert "Cookie" not in request.headers
        assert verify_request(
            settings.internal_service_secret.get_secret_value(),
            request.method,
            path,
            request.headers["X-Service-Timestamp"],
            request.content,
            request.headers["X-Service-Signature"],
            str(actor),
        )
        return httpx.Response(200, json=example)

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = client.get(
        f"/api/websites/{website}/preview?ignored=1",
        headers={"X-Actor-User-Id": str(uuid4()), "X-Request-Id": "preview-test"},
    )
    assert response.status_code == 200
    assert response.headers["X-Request-Id"] == "preview-test"
    assert response.headers["Cache-Control"] == "no-store"
    assert "pf_session=" in response.headers["Set-Cookie"]
    assert response.json() == example
    assert "draft" not in response.json()
    _schema_validator("http", "website-preview").validate(response.json())


def test_website_request_signs_the_exact_publish_body(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    actor = uuid4()
    path = f"/internal/websites/{uuid4()}/publish"
    body = b'{ "slug": "example" }'
    secret = settings.internal_service_secret.get_secret_value()

    def upstream(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.raw_path == path.encode()
        assert request.content == body
        assert request.headers["Content-Type"] == "application/json"
        assert request.headers["X-Actor-User-Id"] == str(actor)
        assert verify_request(
            secret,
            request.method,
            path,
            request.headers["X-Service-Timestamp"],
            request.content,
            request.headers["X-Service-Signature"],
            str(actor),
        )
        return httpx.Response(202)

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = preview.website_request(settings, actor, "POST", path, body)
    assert response.status_code == 202


@pytest.mark.parametrize(
    ("scenario", "status", "code"),
    [
        ("signed_out", 401, "UNAUTHENTICATED"),
        ("wrong_owner", 404, "NOT_FOUND"),
        ("missing", 404, "NOT_FOUND"),
        ("malformed", 404, "NOT_FOUND"),
        ("internal_route", 404, "NOT_FOUND"),
    ],
)
def test_rejected_requests_never_call_website_service(
    scenario: str,
    status: int,
    code: str,
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_call() -> httpx.Client:
        pytest.fail("Request reached the Website Service")

    monkeypatch.setattr(preview, "_website_client", unexpected_call)
    client, actor = owner
    prefix = "/api"
    website_id = str(website)
    if scenario == "signed_out":
        client = TestClient(auth_app)
    elif scenario == "wrong_owner":
        client, _ = sign_in(auth_app, "stranger")
    elif scenario == "missing":
        website_id = str(uuid4())
    elif scenario == "malformed":
        website_id = "malformed"
    elif scenario == "internal_route":
        prefix = "/internal"
    response = client.get(
        f"{prefix}/websites/{website_id}/preview",
        headers={"X-Actor-User-Id": str(actor)},
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    _schema_validator("http", "error-response").validate(response.json())


@pytest.mark.parametrize(
    ("scenario", "status", "code"),
    [
        ("missing", 404, "NOT_FOUND"),
        ("not_ready", 409, "NOT_READY"),
        ("upstream_rejected_signature", 503, "SERVICE_UNAVAILABLE"),
        ("bad_preview", 503, "SERVICE_UNAVAILABLE"),
        ("invalid_json", 503, "SERVICE_UNAVAILABLE"),
        ("redirect", 503, "SERVICE_UNAVAILABLE"),
        ("timeout", 503, "SERVICE_UNAVAILABLE"),
    ],
)
def test_upstream_errors_are_reported_with_safe_public_messages(
    scenario: str,
    status: int,
    code: str,
    owner: tuple[TestClient, UUID],
    website: UUID,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def upstream(request: httpx.Request) -> httpx.Response:
        if scenario == "timeout":
            raise httpx.ReadTimeout("private upstream details", request=request)
        if scenario == "redirect":
            assert request.url.host != "redirect.example"
            return httpx.Response(302, headers={"Location": "https://redirect.example/"})
        if scenario == "invalid_json":
            return httpx.Response(200, content=b"private upstream details")
        upstream_status = {
            "missing": 404,
            "not_ready": 409,
            "upstream_rejected_signature": 401,
        }
        return httpx.Response(
            upstream_status.get(scenario, 200),
            json={"details": "private upstream details"},
        )

    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )
    response = owner[0].get(f"/api/websites/{website}/preview")
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["requestId"] == response.headers["X-Request-Id"]
    assert "private upstream details" not in response.text + caplog.text
