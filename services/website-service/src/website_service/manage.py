"""Unpublish and delete a website for its owner (HTTP API Contracts §4.5, §4.6).

The published files are removed while the website row is locked and before the
transaction commits, so a storage failure changes nothing and can be retried.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, Request, Response
from proofolio_contracts.models import ErrorCode, WebsiteStatus
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from website_service.db_models import DeletedProfile, Website, core_profiles
from website_service.preview import NO_STORE, _error, _signed_actor
from website_service.publisher import SiteStorage
from website_service.validation import validator

logger = logging.getLogger(__name__)
router = APIRouter()
BUSY = {WebsiteStatus.GENERATING, WebsiteStatus.PUBLISHING}
MESSAGES = {
    ErrorCode.NOT_FOUND: (404, "Not Found"),
    ErrorCode.NOT_READY: (409, "The website can't be changed right now."),
    ErrorCode.SERVICE_UNAVAILABLE: (503, "The published files could not be removed."),
}


class Rejected(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code


def _locked(db: Session, website_id: UUID, actor: UUID) -> Website:
    website = db.scalars(
        select(Website).where(Website.id == website_id, Website.user_id == actor).with_for_update()
    ).one_or_none()
    if website is None:
        raise Rejected(ErrorCode.NOT_FOUND)
    return website


def _remove_files(storage: SiteStorage | None, slug: str) -> None:
    if storage is None:
        raise Rejected(ErrorCode.SERVICE_UNAVAILABLE)
    try:
        storage.delete(slug)
    except (BotoCoreError, ClientError) as err:
        logger.warning("Removing published files failed", extra={"event": "website.remove"})
        raise Rejected(ErrorCode.SERVICE_UNAVAILABLE) from err


def _unpublish(
    factory: sessionmaker[Session], storage: SiteStorage | None, website_id: UUID, actor: UUID
) -> dict[str, str]:
    with factory.begin() as db:
        website = _locked(db, website_id, actor)
        slug = website.slug
        if website.status != WebsiteStatus.PUBLISHED or slug is None:
            raise Rejected(ErrorCode.NOT_READY)
        job_id = db.scalar(
            select(core_profiles.c.job_id).where(
                core_profiles.c.id == website.profile_id, core_profiles.c.user_id == actor
            )
        )
        if job_id is None:
            raise Rejected(ErrorCode.NOT_FOUND)
        # False until Core has recorded website.published for this job.
        transitioned = db.scalar(
            text("SELECT core.unpublish_website(:job_id, :actor, :website_id)"),
            {"job_id": job_id, "actor": actor, "website_id": website_id},
        )
        if transitioned is not True:
            raise Rejected(ErrorCode.NOT_READY)
        website.status = WebsiteStatus.PREVIEW_READY
        website.s3_path = None
        website.updated_at = datetime.now(UTC)
        body = {
            "websiteId": str(website_id),
            "slug": slug,
            "status": WebsiteStatus.PREVIEW_READY.value,
        }
        validator("http/website-unpublish-response").validate(body)
        _remove_files(storage, slug)
        return body


def _delete(
    factory: sessionmaker[Session], storage: SiteStorage | None, website_id: UUID, actor: UUID
) -> None:
    with factory.begin() as db:
        website = _locked(db, website_id, actor)
        if website.status in BUSY:
            raise Rejected(ErrorCode.NOT_READY)
        # An UNPUBLISHED site holds no slug: files under its old one belong to another site.
        if website.slug is not None:
            _remove_files(storage, website.slug)
        db.merge(DeletedProfile(profile_id=website.profile_id))
        db.delete(website)


def _website_id(raw: str) -> UUID:
    try:
        return UUID(raw)
    except ValueError:
        raise Rejected(ErrorCode.NOT_FOUND) from None


def _rejected(request: Request, code: ErrorCode) -> JSONResponse:
    status, message = MESSAGES[code]
    return _error(request, status, code, message)


@router.post("/internal/websites/{websiteId}/unpublish")
async def unpublish_website(
    websiteId: str,
    request: Request,
    actor: Annotated[UUID | None, Depends(_signed_actor)],
) -> JSONResponse:
    if actor is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    state = request.app.state
    try:
        body = await run_in_threadpool(
            _unpublish, state.session_factory, state.site_storage, _website_id(websiteId), actor
        )
    except Rejected as exc:
        return _rejected(request, exc.code)
    except SQLAlchemyError:
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return JSONResponse(body, headers=NO_STORE)


@router.delete("/internal/websites/{websiteId}")
async def delete_website(
    websiteId: str,
    request: Request,
    actor: Annotated[UUID | None, Depends(_signed_actor)],
) -> Response:
    if actor is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    state = request.app.state
    try:
        await run_in_threadpool(
            _delete, state.session_factory, state.site_storage, _website_id(websiteId), actor
        )
    except Rejected as exc:
        return _rejected(request, exc.code)
    except SQLAlchemyError:
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return Response(status_code=204, headers=NO_STORE)
