import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from proofolio_http_auth import canonical_request, verify_request
from sqlalchemy import Table, create_engine, event, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from core_backend import auth
from core_backend.config import Settings
from core_backend.db_models import OAuthAccount, SessionRecord, User
from core_backend.main import create_app


@pytest.fixture
def auth_app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-client")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-secret")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "github-client")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", "github-secret")
    app = create_app(Settings())
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def attach(dbapi_connection: object, _record: object) -> None:
        dbapi_connection.execute("ATTACH DATABASE ':memory:' AS core")  # type: ignore[attr-defined]
        dbapi_connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)  # type: ignore[attr-defined]

    for model in (User, OAuthAccount, SessionRecord):
        cast(Table, model.__table__).create(engine)
    app.state.session_factory = sessionmaker(engine, expire_on_commit=False)

    @app.get("/test-protected")
    def protected(user: User = Depends(auth.require_user)) -> dict[str, str]:
        return {"id": str(user.id)}

    @app.post("/api/test-protected")
    def protected_post(user: User = Depends(auth.require_user)) -> dict[str, str]:
        return {"id": str(user.id)}

    return app


@pytest.fixture
def auth_client(auth_app: FastAPI) -> TestClient:
    return TestClient(auth_app, base_url="https://localhost")


def test_standard_postgres_url_initializes_without_psycopg2(app: FastAPI) -> None:
    # Uses the .env.example URL and the real session-factory initialization path.
    response = TestClient(app).get("/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"
    assert app.state.session_factory.kw["bind"].dialect.driver == "psycopg"


def _login(client: TestClient, provider: str) -> str:
    start = client.get(f"/auth/{provider}/start", follow_redirects=False)
    assert start.status_code == 307
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert "repo" not in query["scope"][0]
    callback = client.get(
        f"/auth/{provider}/callback",
        params={"code": "mock", "state": query["state"][0]},
        follow_redirects=False,
    )
    assert callback.status_code == 307
    session_cookies = [
        value
        for value in callback.headers.get_list("set-cookie")
        if value.startswith("pf_session=")
    ]
    assert len(session_cookies) == 1
    session_cookie = session_cookies[0].lower()
    assert "domain=" not in session_cookie
    assert all(
        flag in session_cookie
        for flag in ("httponly", "secure", "samesite=lax", "path=/", "max-age=604800")
    )
    assert client.cookies.get("pf_session"), dict(client.cookies)
    portfolio = client.build_request("GET", "https://mara.localtest.me/")
    assert "cookie" not in portfolio.headers
    me = client.get("/auth/me")
    assert me.status_code == 200, (me.status_code, me.text, dict(client.cookies))
    return str(me.json()["user"]["id"])


def test_login_reuses_provider_identity_without_email_merge(
    auth_app: FastAPI, auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auth,
        "_fetch_identity",
        lambda provider, code, verifier, settings: {
            "id": "provider-123",
            "name": "Alex",
            "email": "same@example.com",
            "avatarUrl": "",
        },
    )
    first = _login(auth_client, "github")
    second = _login(auth_client, "github")
    assert first == second
    third = _login(auth_client, "google")
    assert third != first
    with auth_app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 2
        assert db.scalar(select(func.count()).select_from(OAuthAccount)) == 2
        assert db.scalar(select(func.count()).select_from(SessionRecord)) == 3


def test_missing_session_state_and_csrf(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert auth_client.get("/test-protected").status_code == 401
    assert auth_client.get("/auth/me").status_code == 401
    monkeypatch.setattr(
        auth,
        "_fetch_identity",
        lambda provider, code, verifier, settings: {
            "id": "id",
            "name": "Name",
            "email": "mail@example.com",
            "avatarUrl": "",
        },
    )
    start = auth_client.get("/auth/github/start", follow_redirects=False)
    assert start.status_code == 307
    wrong = auth_client.get("/auth/github/callback?code=mock&state=wrong")
    assert wrong.status_code == 400
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    callback = auth_client.get(
        "/auth/github/callback",
        params={"code": "mock", "state": state},
        follow_redirects=False,
    )
    assert callback.status_code == 307
    # Land on the app root: the frontend sends "/" on to its home page.
    assert callback.headers["location"] == "http://localhost:5173/"
    assert "pf_session=" in callback.headers.get_list("set-cookie")[-1]
    missing = auth_client.post("/api/test-protected")
    assert missing.status_code == 403
    assert missing.json()["error"]["code"] == "CSRF_INVALID"
    csrf = auth_client.get("/auth/me").json()["csrfToken"]
    assert (
        auth_client.post(
            "/api/test-protected", headers={"X-CSRF-Token": csrf}
        ).status_code
        == 200
    )
    assert auth_client.post("/auth/logout").status_code == 403
    assert (
        auth_client.post("/auth/logout", headers={"X-CSRF-Token": csrf}).status_code
        == 204
    )
    assert auth_client.get("/auth/me").status_code == 401


def test_test_login_only_on_local(
    auth_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert auth_client.post("/auth/test-login").status_code == 200
    monkeypatch.setenv("APP_ENV", "prod")
    production_client = TestClient(create_app(Settings()), base_url="https://localhost")
    assert production_client.post("/auth/test-login").status_code == 404


def test_session_hash_and_expiry(auth_app: FastAPI, auth_client: TestClient) -> None:
    response = auth_client.post("/auth/test-login")
    assert response.status_code == 200
    raw = auth_client.cookies["pf_session"]
    with auth_app.state.session_factory() as db:
        record = db.get(SessionRecord, auth.session_hash(raw))
        assert record is not None
        assert record.id != raw
        record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert auth_client.get("/auth/me").status_code == 401


def test_hmac_shared_vectors() -> None:
    path = Path(__file__).resolve().parents[3] / "contracts/hmac/test-vectors.json"
    vectors = json.loads(path.read_text(encoding="utf-8"))
    for case in vectors["cases"]:
        request = case["request"]
        headers = request["headers"]
        actor = headers.get("X-Actor-User-Id", "")
        canonical = canonical_request(
            request["method"],
            request["path"],
            headers["X-Service-Timestamp"],
            request["body"].encode(),
            actor,
        )
        assert canonical.decode() == case["canonicalString"]
        assert verify_request(
            vectors["secret"],
            request["method"],
            request["path"],
            headers["X-Service-Timestamp"],
            request["body"].encode(),
            headers["X-Service-Signature"],
            actor,
            case["verifyAt"],
        ) is (case["expected"] == "valid")


@pytest.mark.parametrize("provider", ["google", "github"])
def test_provider_exchange_uses_pkce_and_identity_only(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, provider: str
) -> None:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/token") or request.url.path.endswith(
            "/access_token"
        ):
            assert "code_verifier=verifier" in request.content.decode()
            return httpx.Response(200, json={"access_token": "ephemeral"})
        assert request.headers["Authorization"] == "Bearer ephemeral"
        if request.url.path.endswith("/emails"):
            return httpx.Response(
                200,
                json=[
                    {"email": "person@example.com", "primary": True, "verified": True}
                ],
            )
        if provider == "google":
            return httpx.Response(
                200,
                json={
                    "sub": "google-123",
                    "name": "Person",
                    "email": "person@example.com",
                    "picture": "https://example.com/avatar",
                },
            )
        return httpx.Response(
            200,
            json={
                "id": 123,
                "login": "person",
                "email": None,
                "avatar_url": "https://example.com/avatar",
            },
        )

    transport = httpx.MockTransport(respond)
    monkeypatch.setattr(
        auth, "_oauth_client", lambda: httpx.Client(transport=transport)
    )
    identity = auth._fetch_identity(provider, "code", "verifier", settings)
    assert identity["id"] == ("google-123" if provider == "google" else "123")
    assert identity["email"] == "person@example.com"
    assert len(seen) == (2 if provider == "google" else 3)
