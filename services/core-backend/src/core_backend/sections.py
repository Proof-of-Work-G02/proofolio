"""Forward an authenticated owner's edit of one draft section to the Website Service
(HTTP API Contracts §3.3a)."""

import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from proofolio_contracts.models import ErrorCode, ErrorResponse
from starlette.responses import JSONResponse

from core_backend.auth import require_user
from core_backend.db_models import User
from core_backend.errors import error_response
from core_backend.orchestration import _schema_validator
from core_backend.preview import NO_STORE, require_owned_website, website_request

logger = logging.getLogger(__name__)
router = APIRouter()
SECTION_ERRORS = {
    404: {ErrorCode.NOT_FOUND},
    409: {ErrorCode.NOT_READY, ErrorCode.EDIT_CONFLICT},
    422: {ErrorCode.VALIDATION_ERROR},
}


async def _body(request: Request) -> bytes:
    return await request.body()


@router.put("/api/websites/{websiteId}/sections/{sectionId}", response_model=None)
def update_section(
    websiteId: str,
    sectionId: str,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
    body: Annotated[bytes, Depends(_body)],
) -> dict[str, object] | JSONResponse:
    website_id = require_owned_website(request, websiteId, user.id)
    # The section id goes into a signed path; only the contract's id shape is forwarded.
    if not _section_id_ok(sectionId):
        raise HTTPException(404, headers=NO_STORE)
    path = f"/internal/websites/{website_id}/sections/{sectionId}"
    try:
        upstream = website_request(
            request.app.state.settings, user.id, "PUT", path, body
        )
        if upstream.status_code in SECTION_ERRORS:
            error = ErrorResponse.model_validate_json(upstream.content).error
            if error.code in SECTION_ERRORS[upstream.status_code]:
                return error_response(
                    upstream.status_code,
                    error.code,
                    error.message,
                    NO_STORE,
                    error.details,
                )
        elif upstream.status_code == 200:
            result = upstream.json()
            if (
                isinstance(result, dict)
                and result.get("websiteId") == str(website_id)
                and _schema_validator("http", "website-preview").is_valid(result)
            ):
                response.headers.update(NO_STORE)
                return result
    except (httpx.HTTPError, ValueError):
        pass

    logger.warning(
        "Website section update failed",
        extra={"event": "website.section_update.failed"},
    )
    raise HTTPException(503, headers=NO_STORE)


def _section_id_ok(section_id: str) -> bool:
    return (
        0 < len(section_id) <= 64
        and section_id.isascii()
        and (section_id[0].isalnum())
        and all(c.isalnum() or c == "-" for c in section_id)
        and section_id == section_id.lower()
    )
