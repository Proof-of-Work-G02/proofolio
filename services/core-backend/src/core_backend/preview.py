"""Authorize browser previews and retrieve drafts over the private Website API."""

import logging
import time
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from proofolio_http_auth import sign_request
from sqlalchemy import Column, MetaData, Table, Uuid, select

from core_backend.auth import db_session, require_user
from core_backend.config import Settings
from core_backend.db_models import Job, Profile, User
from core_backend.logging import request_id
from core_backend.middleware import REQUEST_ID_HEADER
from core_backend.orchestration import _schema_validator

logger = logging.getLogger(__name__)
router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}

# Ownership lookup needs the relationship even before website.generated reaches Core.
# Keep the read-only reference out of Core's migration metadata.
website_reference = Table(
    "websites",
    MetaData(schema="website"),
    Column("id", Uuid, primary_key=True),
    Column("profile_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
)


def _website_client() -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(5, connect=2), follow_redirects=False, trust_env=False
    )


def _fetch_preview(
    settings: Settings, website_id: UUID, actor: UUID
) -> dict[str, object]:
    path = f"/internal/websites/{website_id}/preview"
    timestamp = str(int(time.time()))
    headers = {
        "X-Service-Timestamp": timestamp,
        "X-Actor-User-Id": str(actor),
        "X-Service-Signature": sign_request(
            settings.internal_service_secret.get_secret_value(),
            "GET",
            path,
            timestamp,
            b"",
            str(actor),
        ),
    }
    if current_id := request_id.get():
        headers[REQUEST_ID_HEADER] = current_id
    url = str(settings.website_service_url).removesuffix("/") + path
    try:
        with _website_client() as client:
            response = client.get(url, headers=headers)
        if response.status_code in {404, 409}:
            raise HTTPException(response.status_code, headers=NO_STORE)
        response.raise_for_status()
        body = response.json()
        if (
            response.status_code == 200
            and isinstance(body, dict)
            and body.get("websiteId") == str(website_id)
            and _schema_validator("http", "website-preview").is_valid(body)
        ):
            return body
    except (httpx.HTTPError, ValueError):
        pass

    logger.warning(
        "Website preview request failed", extra={"event": "website.preview.failed"}
    )
    raise HTTPException(503, headers=NO_STORE)


@router.get("/api/websites/{websiteId}/preview")
def website_preview(
    websiteId: str,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    try:
        website_id = UUID(websiteId)
    except ValueError:
        raise HTTPException(404, headers=NO_STORE) from None
    with db_session(request) as db:
        job_id = db.scalar(
            select(Job.id)
            .join(Profile, Profile.job_id == Job.id)
            .join(website_reference, website_reference.c.profile_id == Profile.id)
            .where(
                website_reference.c.id == website_id,
                website_reference.c.user_id == user.id,
                Job.user_id == user.id,
                Profile.user_id == user.id,
            )
        )
    if job_id is None:
        raise HTTPException(404, headers=NO_STORE)

    response.headers.update(NO_STORE)
    return _fetch_preview(request.app.state.settings, website_id, user.id)
