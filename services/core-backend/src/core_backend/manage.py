"""Forward an owner's unpublish or delete to the Website Service
(HTTP API Contracts §3.7, §3.8)."""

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
ERRORS = {404: ErrorCode.NOT_FOUND, 409: ErrorCode.NOT_READY}


def _forward(
    request: Request, user: User, method: str, path: str
) -> httpx.Response | JSONResponse | None:
    """The upstream answer, a relayed contract error, or None when unusable."""
    try:
        upstream = website_request(request.app.state.settings, user.id, method, path)
        if upstream.status_code in ERRORS:
            error = ErrorResponse.model_validate_json(upstream.content).error
            if error.code == ERRORS[upstream.status_code]:
                return error_response(
                    upstream.status_code, error.code, error.message, NO_STORE
                )
            return None
        return upstream
    except (httpx.HTTPError, ValueError):
        return None


def _unavailable(event: str) -> HTTPException:
    logger.warning("Website change request failed", extra={"event": event})
    return HTTPException(503, headers=NO_STORE)


@router.post("/api/websites/{websiteId}/unpublish", response_model=None)
def unpublish_website(
    websiteId: str,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
) -> dict[str, object] | JSONResponse:
    website_id = require_owned_website(request, websiteId, user.id)
    path = f"/internal/websites/{website_id}/unpublish"
    upstream = _forward(request, user, "POST", path)
    if isinstance(upstream, JSONResponse):
        return upstream
    if upstream is not None and upstream.status_code == 200:
        try:
            result = upstream.json()
        except ValueError:
            result = None
        if (
            isinstance(result, dict)
            and result.get("websiteId") == str(website_id)
            and _schema_validator("http", "website-unpublish-response").is_valid(result)
        ):
            response.headers.update(NO_STORE)
            return result
    raise _unavailable("website.unpublish.failed")


@router.delete("/api/websites/{websiteId}", status_code=204, response_model=None)
def delete_website(
    websiteId: str,
    request: Request,
    user: Annotated[User, Depends(require_user)],
) -> Response:
    website_id = require_owned_website(request, websiteId, user.id)
    upstream = _forward(request, user, "DELETE", f"/internal/websites/{website_id}")
    if isinstance(upstream, JSONResponse):
        return upstream
    if upstream is not None and upstream.status_code == 204:
        return Response(status_code=204, headers=NO_STORE)
    raise _unavailable("website.delete.failed")
