"""OAuth sign-in and database-backed browser sessions."""

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Request
from proofolio_contracts.models import ErrorCode
from proofolio_db.migrations import psycopg_url
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import JSONResponse, RedirectResponse, Response

from core_backend.config import Settings
from core_backend.db_models import OAuthAccount, SessionRecord, User
from core_backend.errors import error_response

router = APIRouter(prefix="/auth")
SESSION_DAYS = 7
OAUTH_COOKIE = "pf_oauth"


def db_session(request: Request) -> Session:
    return session_factory(request.app)()


def session_factory(app: Any) -> sessionmaker[Session]:
    if not hasattr(app.state, "session_factory"):
        settings: Settings = app.state.settings
        engine = create_engine(
            psycopg_url(str(settings.database_url)), pool_pre_ping=True
        )
        app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
    factory: sessionmaker[Session] = app.state.session_factory
    return factory


def session_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _session_user(request: Request, db: Session) -> tuple[User, SessionRecord] | None:
    raw = request.cookies.get("pf_session")
    if not raw:
        return None
    record = db.get(SessionRecord, session_hash(raw))
    now = datetime.now(UTC)
    if record is None or _utc(record.expires_at) <= now:
        return None
    user = db.get(User, record.user_id)
    if user is None:
        return None
    record.last_seen_at = now
    record.expires_at = now + timedelta(days=SESSION_DAYS)
    db.commit()
    return user, record


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def require_user(request: Request, response: Response) -> User:
    with db_session(request) as db:
        result = _session_user(request, db)
        if result is None:
            from fastapi import HTTPException

            raise HTTPException(401)
        _cookie(
            response, "pf_session", request.cookies["pf_session"], SESSION_DAYS * 86400
        )
        return result[0]


def _cookie(response: Response, key: str, value: str, max_age: int) -> None:
    response.set_cookie(
        key,
        value,
        max_age=max_age,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def _provider_config(
    settings: Settings, provider: str
) -> tuple[str, str, str, str, str]:
    if provider == "google":
        return (
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret.get_secret_value(),
            "https://accounts.google.com/o/oauth2/v2/auth",
            "https://oauth2.googleapis.com/token",
            "openid email profile",
        )
    return (
        settings.github_oauth_client_id,
        settings.github_oauth_client_secret.get_secret_value(),
        "https://github.com/login/oauth/authorize",
        "https://github.com/login/oauth/access_token",
        "read:user user:email",
    )


def _flow_signature(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _flow_cookie(settings: Settings, provider: str, state: str, verifier: str) -> str:
    payload = f"{provider}:{state}:{verifier}:{int(datetime.now(UTC).timestamp())}"
    signature = _flow_signature(settings.session_secret.get_secret_value(), payload)
    return f"{payload}:{signature}"


def _check_flow(
    settings: Settings, provider: str, state: str, raw: str | None
) -> str | None:
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) != 5:
        return None
    saved_provider, saved_state, verifier, issued, signature = parts
    payload = ":".join(parts[:-1])
    expected = _flow_signature(settings.session_secret.get_secret_value(), payload)
    try:
        age = int(datetime.now(UTC).timestamp()) - int(issued)
    except ValueError:
        return None
    if not (0 <= age <= 600) or not hmac.compare_digest(signature, expected):
        return None
    if saved_provider != provider or not hmac.compare_digest(saved_state, state):
        return None
    return verifier


def _redirect_uri(settings: Settings, provider: str) -> str:
    return (
        f"{str(settings.oauth_redirect_base_url).rstrip('/')}/auth/{provider}/callback"
    )


@router.get("/{provider}/start")
def start(provider: str, request: Request) -> Response:
    if provider not in {"google", "github"}:
        return error_response(404, ErrorCode.NOT_FOUND, "Provider not found.")
    settings: Settings = request.app.state.settings
    client_id, secret, authorize_url, _, scope = _provider_config(settings, provider)
    if not client_id or not secret:
        return error_response(
            503, ErrorCode.SERVICE_UNAVAILABLE, "Login provider unavailable."
        )
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    query = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": _redirect_uri(settings, provider),
            "response_type": "code",
            "scope": scope,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = RedirectResponse(f"{authorize_url}?{query}")
    _cookie(
        response, OAUTH_COOKIE, _flow_cookie(settings, provider, state, verifier), 600
    )
    return response


def _fetch_identity(
    provider: str, code: str, verifier: str, settings: Settings
) -> dict[str, str]:
    client_id, client_secret, _, token_url, _ = _provider_config(settings, provider)
    with _oauth_client() as client:
        token_response = client.post(
            token_url,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": code,
                "redirect_uri": _redirect_uri(settings, provider),
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
        )
        token_response.raise_for_status()
        access_token = token_response.json()["access_token"]
        url = (
            "https://openidconnect.googleapis.com/v1/userinfo"
            if provider == "google"
            else "https://api.github.com/user"
        )
        profile_response = client.get(
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/json",
            },
        )
        profile_response.raise_for_status()
        profile: dict[str, Any] = profile_response.json()
        if provider == "github" and not profile.get("email"):
            email_response = client.get(
                "https://api.github.com/user/emails",
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
            )
            email_response.raise_for_status()
            emails = email_response.json()
            profile["email"] = next(
                (
                    item["email"]
                    for item in emails
                    if item.get("primary") and item.get("verified")
                ),
                "",
            )
    identity = str(
        (profile.get("sub") if provider == "google" else profile.get("id")) or ""
    )
    if not identity:
        raise ValueError("Missing provider identity")
    return {
        "id": identity,
        "name": str(profile.get("name") or profile.get("login") or ""),
        "email": str(profile.get("email") or ""),
        "avatarUrl": str(
            (
                profile.get("picture")
                if provider == "google"
                else profile.get("avatar_url")
            )
            or ""
        ),
    }


def _oauth_client() -> httpx.Client:
    return httpx.Client(timeout=10)


def _create_session(db: Session, user: User) -> tuple[str, SessionRecord]:
    raw = secrets.token_urlsafe(48)
    record = SessionRecord(
        id=session_hash(raw),
        user_id=user.id,
        csrf_token=secrets.token_urlsafe(32),
        expires_at=datetime.now(UTC) + timedelta(days=SESSION_DAYS),
    )
    db.add(record)
    db.commit()
    return raw, record


def _find_or_create(db: Session, provider: str, identity: dict[str, str]) -> User:
    account = db.scalar(
        select(OAuthAccount).where(
            OAuthAccount.provider == provider,
            OAuthAccount.provider_user_id == identity["id"],
        )
    )
    if account is not None:
        user = db.get(User, account.user_id)
        assert user is not None
        return user
    user = User(name=identity["name"], email=identity["email"])
    db.add(user)
    db.flush()
    db.add(
        OAuthAccount(
            user_id=user.id, provider=provider, provider_user_id=identity["id"]
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        account = db.scalar(
            select(OAuthAccount).where(
                OAuthAccount.provider == provider,
                OAuthAccount.provider_user_id == identity["id"],
            )
        )
        if account is None:
            raise
        user = db.get(User, account.user_id)
        assert user is not None
    return user


@router.get("/{provider}/callback")
def callback(
    provider: str, request: Request, code: str = "", state: str = ""
) -> Response:
    if provider not in {"google", "github"}:
        return error_response(404, ErrorCode.NOT_FOUND, "Provider not found.")
    settings: Settings = request.app.state.settings
    verifier = _check_flow(settings, provider, state, request.cookies.get(OAUTH_COOKIE))
    if not verifier or not code:
        return error_response(400, ErrorCode.BAD_REQUEST, "Invalid login callback.")
    try:
        identity = _fetch_identity(provider, code, verifier, settings)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        return error_response(
            400, ErrorCode.BAD_REQUEST, "Login provider rejected the request."
        )
    with db_session(request) as db:
        user = _find_or_create(db, provider, identity)
        raw, _ = _create_session(db, user)
    response = RedirectResponse(f"{str(settings.frontend_url).rstrip('/')}/new")
    response.delete_cookie(
        OAUTH_COOKIE, path="/", secure=True, httponly=True, samesite="lax"
    )
    _cookie(response, "pf_session", raw, SESSION_DAYS * 86400)
    return response


@router.get("/me")
def me(request: Request) -> Response:
    with db_session(request) as db:
        result = _session_user(request, db)
        if result is None:
            return error_response(401, ErrorCode.UNAUTHENTICATED, "Sign in required.")
        user, record = result
        response = JSONResponse(
            {
                "user": {
                    "id": str(user.id),
                    "name": user.name,
                    "email": user.email,
                    "avatarUrl": None,
                },
                "csrfToken": record.csrf_token,
            }
        )
        _cookie(
            response, "pf_session", request.cookies["pf_session"], SESSION_DAYS * 86400
        )
        return response


@router.post("/logout")
def logout(request: Request) -> Response:
    with db_session(request) as db:
        result = _session_user(request, db)
        if result is None:
            return error_response(401, ErrorCode.UNAUTHENTICATED, "Sign in required.")
        _, record = result
        if not hmac.compare_digest(
            request.headers.get("X-CSRF-Token", ""), record.csrf_token
        ):
            return error_response(403, ErrorCode.CSRF_INVALID, "Invalid CSRF token.")
        db.delete(record)
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(
        "pf_session", path="/", secure=True, httponly=True, samesite="lax"
    )
    return response


@router.post("/test-login")
def test_login(request: Request) -> Response:
    settings: Settings = request.app.state.settings
    if (
        settings.app_env != "local"
        or settings.frontend_url.host not in {"localhost", "127.0.0.1"}
        or settings.oauth_redirect_base_url.host not in {"localhost", "127.0.0.1"}
    ):
        return error_response(404, ErrorCode.NOT_FOUND, "Not found.")
    with db_session(request) as db:
        user = _find_or_create(
            db,
            "github",
            {
                "id": "local-test-user",
                "name": "Local Test User",
                "email": "test@localhost",
                "avatarUrl": "",
            },
        )
        raw, _ = _create_session(db, user)
    response = JSONResponse({"userId": str(user.id)})
    _cookie(response, "pf_session", raw, SESSION_DAYS * 86400)
    return response
