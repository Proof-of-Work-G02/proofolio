"""Read a stored draft only after verifying the signed actor and ownership."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from proofolio_contracts.models import Detail, Error, ErrorCode, ErrorResponse
from proofolio_http_auth import verify_request
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.responses import JSONResponse

from website_service.config import Settings
from website_service.db_models import Website
from website_service.validation import validator

router = APIRouter()
NO_STORE = {"Cache-Control": "no-store"}


async def _signed_actor(request: Request) -> UUID | None:
    signature = request.headers.get("X-Service-Signature", "")
    timestamp = request.headers.get("X-Service-Timestamp", "")
    actor = request.headers.get("X-Actor-User-Id", "")
    raw_path = request.scope.get("raw_path")
    if not (
        signature
        and signature.isascii()
        and timestamp
        and timestamp.isascii()
        and actor.isascii()
        and raw_path
    ):
        return None
    try:
        actor_id = UUID(actor)
        query = request.scope["query_string"]
        target = (raw_path + (b"?" + query if query else b"")).decode("ascii")
    except ValueError:
        return None

    settings: Settings = request.app.state.settings
    if verify_request(
        settings.internal_service_secret.get_secret_value(),
        request.method,
        target,
        timestamp,
        await request.body(),
        signature,
        actor,
    ):
        return actor_id
    return None


def _error(
    request: Request,
    status: int,
    code: ErrorCode,
    message: str,
    details: list[Detail] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=Error(code=code, message=message, requestId=request.state.request_id, details=details)
    )
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True), status_code=status, headers=NO_STORE
    )


@router.get("/internal/websites/{websiteId}/preview")
def website_preview(
    websiteId: str,
    request: Request,
    actor_id: Annotated[UUID | None, Depends(_signed_actor)],
) -> JSONResponse:
    if actor_id is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    try:
        website_id = UUID(websiteId)
    except ValueError:
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")

    factory: sessionmaker[Session] = request.app.state.session_factory
    try:
        with factory() as db:
            row = db.execute(
                select(
                    Website.profile_id,
                    Website.status,
                    Website.template_id,
                    Website.template_version,
                    Website.draft_content,
                ).where(Website.id == website_id, Website.user_id == actor_id)
            ).one_or_none()
    except SQLAlchemyError:
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    if row is None:
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")
    draft = row.draft_content
    if draft is None:
        return _error(request, 409, ErrorCode.NOT_READY, "Website draft is unavailable.")
    if not isinstance(draft, dict):
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")

    preview = {
        "schemaVersion": draft.get("schemaVersion"),
        "websiteId": str(website_id),
        "profileId": str(row.profile_id),
        "templateId": row.template_id,
        "templateVersion": row.template_version,
        "status": row.status,
        "content": draft.get("content"),
    }
    if not validator("http/website-preview").is_valid(preview):
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return JSONResponse(preview, headers=NO_STORE)
