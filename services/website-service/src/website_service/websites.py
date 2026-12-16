"""GET /internal/websites: the acting user's websites, newest first (HTTP API
Contracts §4.4, BE-25). Core adds the jobId and serves GET /api/websites."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from proofolio_contracts.models import ErrorCode
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import JSONResponse

from website_service.db_models import Website
from website_service.preview import NO_STORE, _error, _signed_actor
from website_service.validation import validator

router = APIRouter()


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@router.get("/internal/websites")
def list_websites(
    request: Request,
    actor_id: Annotated[UUID | None, Depends(_signed_actor)],
) -> JSONResponse:
    if actor_id is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    factory: sessionmaker[Session] = request.app.state.session_factory
    try:
        with factory() as db:
            rows = db.execute(
                select(
                    Website.id,
                    Website.profile_id,
                    Website.status,
                    Website.template_id,
                    Website.slug,
                    Website.published_url,
                    Website.created_at,
                    Website.updated_at,
                )
                .where(Website.user_id == actor_id)
                .order_by(Website.created_at.desc(), Website.id.desc())
            ).all()
    except SQLAlchemyError:
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")

    websites = []
    for row in rows:
        website: dict[str, str] = {
            "websiteId": str(row.id),
            "profileId": str(row.profile_id),
            "status": row.status,
            "templateId": row.template_id,
            "createdAt": _timestamp(row.created_at),
            "updatedAt": _timestamp(row.updated_at),
        }
        if row.slug:
            website["slug"] = row.slug
        # An unpublished site keeps its old URL in the row; only a live site has one.
        if row.published_url and row.status == "PUBLISHED":
            website["url"] = row.published_url
        websites.append(website)
    body = {"websites": websites}
    if not validator("http/internal-website-list-response").is_valid(body):
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return JSONResponse(body, headers=NO_STORE)
