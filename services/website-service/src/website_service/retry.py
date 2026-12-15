"""Reset an owned generation failure through the private Website API."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from proofolio_contracts.models import ErrorCode
from sqlalchemy.exc import SQLAlchemyError

from website_service.generation import GenerationStore
from website_service.preview import NO_STORE, _error, _signed_actor

router = APIRouter()


@router.post("/internal/websites/{websiteId}/retry-generation")
def retry_generation(
    websiteId: str,
    request: Request,
    actor: Annotated[UUID | None, Depends(_signed_actor)],
) -> Response:
    if actor is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    try:
        website_id = UUID(websiteId)
    except ValueError:
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")

    try:
        failure = GenerationStore(request.app.state.session_factory).reset_failed(website_id, actor)
    except SQLAlchemyError:
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    if failure == ErrorCode.NOT_FOUND:
        return _error(request, 404, failure, "Not Found")
    if failure == ErrorCode.JOB_NOT_RETRYABLE:
        return _error(request, 409, failure, "Website generation has not failed.")
    return Response(status_code=200, headers=NO_STORE)
