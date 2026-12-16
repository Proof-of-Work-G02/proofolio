"""BE-25: GET /internal/websites lists the signed actor's websites, newest first."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from proofolio_http_auth import sign_request
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker
from test_generation_intake import factory

from website_service.config import Settings
from website_service.db_models import Website
from website_service.main import create_app
from website_service.validation import validator

__all__ = ["factory"]  # shared PostgreSQL fixture
SECRET = "list-test-secret"
ROUTE = "/internal/websites"


def app_client(factory: sessionmaker[Session] | None = None) -> TestClient:
    app = create_app(
        Settings(
            database_url=PostgresDsn("postgresql://localhost/proofolio"),
            internal_service_secret=SecretStr(SECRET),
            sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/generation"),
            sqs_dlq_url_website_generation=AnyHttpUrl("http://localhost/generation-dlq"),
            sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/publishing"),
            sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/results"),
        )
    )
    if factory is not None:
        app.state.session_factory = factory  # No lifespan: no consumers start.
    return TestClient(app)


def signed(actor: str, *, route: str = ROUTE, timestamp: int | None = None) -> dict[str, str]:
    stamp = str(int(time.time()) if timestamp is None else timestamp)
    return {
        "X-Actor-User-Id": actor,
        "X-Service-Timestamp": stamp,
        "X-Service-Signature": sign_request(SECRET, "GET", route, stamp, b"", actor),
        "X-Request-Id": "list-test",
    }


@pytest.mark.parametrize("problem", ["missing", "actor", "query", "expired", "not_uuid"])
def test_bad_credentials_are_rejected_before_the_database(problem: str) -> None:
    actor = str(uuid4())
    headers = signed(actor, timestamp=int(time.time()) - 120 if problem == "expired" else None)
    route = ROUTE
    if problem == "missing":
        del headers["X-Service-Signature"]
    elif problem == "actor":
        headers["X-Actor-User-Id"] = str(uuid4())  # Signed for someone else.
    elif problem == "query":
        route += f"?userId={uuid4()}"  # The signature covers the query string.
    elif problem == "not_uuid":
        headers = signed("user-123")
    response = app_client().get(route, headers=headers)  # No database is configured.
    assert response.status_code == 401
    assert response.json()["error"] == {
        "code": "UNAUTHENTICATED",
        "message": "Unauthorized",
        "requestId": "list-test",
    }


@pytest.fixture
def db(factory: sessionmaker[Session]) -> Iterator[sessionmaker[Session]]:
    yield factory


def add_user(factory: sessionmaker[Session]) -> UUID:
    user = uuid4()
    with factory.begin() as db:
        db.execute(
            text("INSERT INTO core.users (id, email, name) VALUES (:u, :e, 'Test')"),
            {"u": user, "e": f"{user}@example.com"},
        )
    return user


def add_website(
    factory: sessionmaker[Session], user: UUID, created: datetime, **values: Any
) -> tuple[UUID, UUID]:
    job, profile, website = uuid4(), uuid4(), uuid4()
    with factory.begin() as db:
        db.execute(
            text(
                "INSERT INTO core.jobs (id, user_id, template_id, status)"
                " VALUES (:j, :u, 'classic', 'PREVIEW_READY')"
            ),
            {"j": job, "u": user},
        )
        db.execute(
            text(
                "INSERT INTO core.profiles (id, job_id, user_id, profile_data)"
                " VALUES (:p, :j, :u, '{}'::jsonb)"
            ),
            {"p": profile, "j": job, "u": user},
        )
        db.add(
            Website(
                id=website,
                user_id=user,
                profile_id=profile,
                template_id="classic",
                created_at=created,
                updated_at=created + timedelta(minutes=2),
                **{"status": "PREVIEW_READY", **values},
            )
        )
    return website, profile


def listed(factory: sessionmaker[Session], user: UUID) -> list[dict[str, Any]]:
    response = app_client(factory).get(ROUTE, headers=signed(str(user)))
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    validator("http/internal-website-list-response").validate(response.json())
    websites: list[dict[str, Any]] = response.json()["websites"]
    return websites


def test_lists_only_the_actors_websites_newest_first(db: sessionmaker[Session]) -> None:
    user, other = add_user(db), add_user(db)
    start = datetime(2026, 12, 1, 10, tzinfo=UTC)
    older, older_profile = add_website(
        db,
        user,
        start,
        status="PUBLISHED",
        slug=f"site-{uuid4().hex[:8]}",
        published_url="https://site.localhost",
    )
    newer, _ = add_website(db, user, start + timedelta(days=1), status="GENERATING")
    add_website(db, other, start + timedelta(days=2))

    websites = listed(db, user)

    assert [w["websiteId"] for w in websites] == [str(newer), str(older)]
    assert websites[0] == {
        "websiteId": str(newer),
        "profileId": websites[0]["profileId"],
        "status": "GENERATING",
        "templateId": "classic",
        "createdAt": "2026-12-02T10:00:00Z",
        "updatedAt": "2026-12-02T10:02:00Z",
    }
    assert websites[1]["profileId"] == str(older_profile)
    assert websites[1]["url"] == "https://site.localhost"
    assert websites[1]["slug"].startswith("site-")


def test_only_a_live_site_has_a_url(db: sessionmaker[Session]) -> None:
    user = add_user(db)
    add_website(
        db,
        user,
        datetime(2026, 12, 1, tzinfo=UTC),
        status="UNPUBLISHED",
        published_url="https://old.localhost",
    )
    (website,) = listed(db, user)
    assert website["status"] == "UNPUBLISHED"
    assert "url" not in website and "slug" not in website


def test_no_websites_is_an_empty_array(db: sessionmaker[Session]) -> None:
    assert listed(db, add_user(db)) == []
