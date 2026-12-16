"""GET /api/websites: the signed-in user's websites for "My sites" (HTTP API
Contracts §3.6, BE-25).

The Website Service owns the websites and lists them for the signed actor
(GET /internal/websites, §4.4). Core adds each website's jobId from the profile
it was generated from, keeping only profiles of the same user.
"""

import logging
from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from core_backend.auth import db_session, require_user
from core_backend.db_models import Job, Profile, User
from core_backend.orchestration import _schema_validator
from core_backend.preview import NO_STORE, website_request

logger = logging.getLogger(__name__)
router = APIRouter()


def _internal_websites(request: Request, user_id: UUID) -> list[dict[str, Any]]:
    try:
        response = website_request(
            request.app.state.settings, user_id, "GET", "/internal/websites"
        )
        body = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        body = None
    if body is None or not _schema_validator(
        "http", "internal-website-list-response"
    ).is_valid(body):
        logger.warning(
            "Website list request failed", extra={"event": "website.list.failed"}
        )
        raise HTTPException(503, headers=NO_STORE)
    websites: list[dict[str, Any]] = body["websites"]
    return websites


def _job_ids(request: Request, user_id: UUID, profile_ids: set[UUID]) -> dict[str, str]:
    if not profile_ids:
        return {}
    with db_session(request) as db:
        rows = db.execute(
            select(Profile.id, Profile.job_id)
            .join(Job, Job.id == Profile.job_id)
            .where(
                Profile.id.in_(profile_ids),
                Profile.user_id == user_id,
                Job.user_id == user_id,
            )
        ).all()
    return {str(profile_id): str(job_id) for profile_id, job_id in rows}


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


@router.get("/api/websites")
def list_websites(
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object]:
    internal = _internal_websites(request, user.id)
    profile_ids = {
        parsed for item in internal if (parsed := _uuid(item["profileId"])) is not None
    }
    jobs = _job_ids(request, user.id, profile_ids)

    websites = []
    for item in internal:  # Already newest first.
        job_id = jobs.get(str(_uuid(item["profileId"])))
        if job_id is None:
            # Not this user's profile in Core: never show it.
            logger.warning(
                "Website without a matching job skipped",
                extra={"event": "website.list.skipped", "websiteId": item["websiteId"]},
            )
            continue
        summary = {key: value for key, value in item.items() if key != "profileId"}
        websites.append({"websiteId": item["websiteId"], "jobId": job_id, **summary})

    body: dict[str, object] = {"websites": websites}
    if not _schema_validator("http", "website-list-response").is_valid(body):
        logger.error(
            "Website list failed validation", extra={"event": "website.list.invalid"}
        )
        raise HTTPException(503, headers=NO_STORE)
    response.headers.update(NO_STORE)
    return body
