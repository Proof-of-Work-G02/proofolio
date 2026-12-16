"""BE-25: GET /api/websites (My sites)."""

from collections.abc import Callable
from typing import Any, cast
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

Upstream = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def profiles(auth_app: FastAPI, job_tables: None) -> None:
    engine = auth_app.state.session_factory.kw["bind"]
    with engine.begin() as db:
        cast(Table, Profile.__table__).create(db)


def add_profile(
    app: FastAPI, user_id: UUID, status: str = "PREVIEW_READY"
) -> tuple[str, str]:
    job = add_job(app, user_id, status=status)
    profile_id = uuid4()
    with app.state.session_factory.begin() as db:
        db.add(
            Profile(id=profile_id, user_id=user_id, job_id=UUID(job), profile_data={})
        )
    return job, str(profile_id)


def summary(profile_id: str, **values: Any) -> dict[str, Any]:
    return {
        "websiteId": str(uuid4()),
        "profileId": profile_id,
        "status": "PREVIEW_READY",
        "templateId": "classic",
        "createdAt": "2026-12-01T10:00:00Z",
        "updatedAt": "2026-12-01T10:05:00Z",
        **values,
    }


def serve(monkeypatch: pytest.MonkeyPatch, upstream: Upstream) -> None:
    monkeypatch.setattr(
        preview,
        "_website_client",
        lambda: httpx.Client(transport=httpx.MockTransport(upstream)),
    )


def internal_list(
    settings: Settings, actor: UUID, websites: list[dict[str, Any]]
) -> Upstream:
    """The Website Service: answers only a correctly signed request for actor."""

    def upstream(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.raw_path == b"/internal/websites"
        assert request.headers["X-Actor-User-Id"] == str(actor)
        assert "Cookie" not in request.headers
        assert verify_request(
            settings.internal_service_secret.get_secret_value(),
            "GET",
            "/internal/websites",
            request.headers["X-Service-Timestamp"],
            request.content,
            request.headers["X-Service-Signature"],
            str(actor),
        )
        return httpx.Response(200, json={"websites": websites})

    return upstream


def assert_contract(body: Any) -> None:
    _schema_validator("http", "website-list-response").validate(body)


@pytest.mark.usefixtures("profiles")
def test_published_sites_include_the_live_url_and_the_job(
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, actor = owner
    published_job, published_profile = add_profile(auth_app, actor, "PUBLISHED")
    preview_job, preview_profile = add_profile(auth_app, actor)
    newest = summary(preview_profile, createdAt="2026-12-02T10:00:00Z")
    live = summary(
        published_profile,
        status="PUBLISHED",
        slug="alex-popescu",
        url="https://alex-popescu.localhost",
    )
    serve(monkeypatch, internal_list(settings, actor, [newest, live]))

    response = client.get("/api/websites")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert_contract(body)
    first, second = body["websites"]
    assert first == {
        "websiteId": newest["websiteId"],
        "jobId": preview_job,
        "status": "PREVIEW_READY",
        "templateId": "classic",
        "createdAt": "2026-12-02T10:00:00Z",
        "updatedAt": "2026-12-01T10:05:00Z",
    }
    assert (second["jobId"], second["status"]) == (published_job, "PUBLISHED")
    assert (second["slug"], second["url"]) == (
        "alex-popescu",
        "https://alex-popescu.localhost",
    )


@pytest.mark.usefixtures("profiles")
def test_a_user_sees_only_their_own_websites(
    auth_app: FastAPI,
    owner: tuple[TestClient, UUID],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, actor = owner
    stranger, stranger_id = sign_in(auth_app, "stranger")
    own_job, own_profile = add_profile(auth_app, actor)
    _, foreign_profile = add_profile(auth_app, stranger_id)
    lists = {
        actor: [summary(own_profile)],
        stranger_id: [summary(foreign_profile)],
    }

    def upstream(request: httpx.Request) -> httpx.Response:
        user = UUID(request.headers["X-Actor-User-Id"])
        return internal_list(settings, user, lists[user])(request)

    serve(monkeypatch, upstream)
    mine = client.get("/api/websites").json()["websites"]
    theirs = stranger.get("/api/websites").json()["websites"]
    assert [w["jobId"] for w in mine] == [own_job]
    assert [w["websiteId"] for w in theirs] == [lists[stranger_id][0]["websiteId"]]

    # Even if the Website Service returned another user's profile, Core drops it.
    lists[actor].append(summary(foreign_profile))
    lists[actor].append(summary(str(uuid4())))  # A profile Core does not know.
    assert [w["jobId"] for w in client.get("/api/websites").json()["websites"]] == [
        own_job
    ]


@pytest.mark.usefixtures("profiles")
def test_empty_list_is_an_empty_array(
    owner: tuple[TestClient, UUID],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, actor = owner
    serve(monkeypatch, internal_list(settings, actor, []))
    response = client.get("/api/websites")
    assert response.status_code == 200
    assert response.json() == {"websites": []}


def test_sign_in_required(auth_app: FastAPI) -> None:
    response = TestClient(auth_app, base_url="https://localhost").get("/api/websites")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


@pytest.mark.usefixtures("profiles")
@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(
            401, json={"error": {"code": "UNAUTHENTICATED", "message": "x"}}
        ),
        httpx.Response(500, text="boom"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"websites": [{"websiteId": "w"}]}),
    ],
)
def test_website_service_problems_are_503(
    owner: tuple[TestClient, UUID],
    monkeypatch: pytest.MonkeyPatch,
    answer: httpx.Response,
) -> None:
    client, _ = owner
    serve(monkeypatch, lambda _request: answer)
    response = client.get("/api/websites")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


@pytest.mark.usefixtures("profiles")
def test_unreachable_website_service_is_503(
    owner: tuple[TestClient, UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = owner

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    serve(monkeypatch, down)
    assert client.get("/api/websites").status_code == 503
