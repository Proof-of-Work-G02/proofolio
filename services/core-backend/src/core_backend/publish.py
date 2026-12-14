"""Forward an authenticated owner's publication request to the Website Service."""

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
PUBLISH_ERRORS = {
    404: {ErrorCode.NOT_FOUND},
    409: {ErrorCode.SLUG_TAKEN, ErrorCode.SLUG_CONFLICT, ErrorCode.NOT_READY},
    422: {ErrorCode.VALIDATION_ERROR},
}
PUBLISH_STATUSES = {200: "PUBLISHED", 202: "PUBLISHING"}


async def _body(request: Request) -> bytes:
    return await request.body()


@router.post("/api/websites/{websiteId}/publish", response_model=None)
def publish_website(
    websiteId: str,
    request: Request,
    response: Response,
    user: Annotated[User, Depends(require_user)],
    body: Annotated[bytes, Depends(_body)],
) -> dict[str, object] | JSONResponse:
    website_id = require_owned_website(request, websiteId, user.id)
    path = f"/internal/websites/{website_id}/publish"
    try:
        upstream = website_request(
            request.app.state.settings, user.id, "POST", path, body
        )
        if upstream.status_code in PUBLISH_ERRORS:
            error = ErrorResponse.model_validate_json(upstream.content).error
            if error.code in PUBLISH_ERRORS[upstream.status_code]:
                return error_response(
                    upstream.status_code,
                    error.code,
                    error.message,
                    NO_STORE,
                    error.details,
                )
        elif upstream.status_code in PUBLISH_STATUSES:
            result = upstream.json()
            if (
                isinstance(result, dict)
                and result.get("websiteId") == str(website_id)
                and result.get("status") == PUBLISH_STATUSES[upstream.status_code]
                and _schema_validator("http", "publish-response").is_valid(result)
            ):
                response.status_code = upstream.status_code
                response.headers.update(NO_STORE)
                return result
    except (httpx.HTTPError, ValueError):
        pass

    logger.warning(
        "Website publish request failed", extra={"event": "website.publish.failed"}
    )
    raise HTTPException(503, headers=NO_STORE)
