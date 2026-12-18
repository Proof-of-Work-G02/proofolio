"""PUT /internal/websites/{websiteId}/sections/{sectionId}: replace one section's data in the
stored draft (HTTP API Contracts §4.1a). The whole edited draft is validated against the
WebsiteDraft schema before it is stored, so an edit can never make a draft the renderer or
the publisher would reject."""

import copy
import re
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from jsonschema import ValidationError as SchemaValidationError
from proofolio_contracts.models import Detail, ErrorCode, SectionUpdateRequest, WebsiteStatus
from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from website_service.db_models import Website
from website_service.preview import NO_STORE, _error, _signed_actor
from website_service.validation import validator

router = APIRouter()
SECTION_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
EDITABLE = {WebsiteStatus.PREVIEW_READY, WebsiteStatus.PUBLISH_FAILED}
MAX_DETAILS = 10


class EditRejected(Exception):
    def __init__(self, code: ErrorCode, details: list[Detail] | None = None) -> None:
        self.code = code
        self.details = details


def _field(error: SchemaValidationError) -> str:
    path = ".".join(str(part) for part in error.absolute_path)
    return path or "data"


def apply_section_update(
    draft: dict[str, JsonValue], section_id: str, data: dict[str, JsonValue]
) -> dict[str, JsonValue]:
    """The draft with one section's `data` replaced, or EditRejected.

    The section's id, type and position never change. The result must be a valid WebsiteDraft.
    """
    content = draft.get("content")
    sections = content.get("sections") if isinstance(content, dict) else None
    if not isinstance(sections, list):
        raise EditRejected(ErrorCode.NOT_READY)
    index = next(
        (i for i, s in enumerate(sections) if isinstance(s, dict) and s.get("id") == section_id),
        None,
    )
    if index is None:
        raise EditRejected(ErrorCode.NOT_FOUND)

    edited = copy.deepcopy(draft)
    edited_content = edited["content"]
    assert isinstance(edited_content, dict)
    edited_sections = edited_content["sections"]
    assert isinstance(edited_sections, list)
    section = edited_sections[index]
    assert isinstance(section, dict)
    section["data"] = data

    # Validate the full draft. For a clearer message, the section's own `data` schema errors
    # are reported first; the draft's `oneOf` would only say "not valid under any schema".
    stored = {k: v for k, v in edited.items() if k in {"schemaVersion", "content"}}
    errors = sorted(
        validator("website/website-draft").iter_errors(stored), key=lambda e: list(e.absolute_path)
    )
    if errors:
        section_type = str(section.get("type", "")).lower()
        details: list[Detail] = []
        try:
            section_errors = validator(f"website/sections/{section_type}").iter_errors(data)
            details = [Detail(field=_field(e), message=e.message) for e in section_errors]
        except (OSError, ValueError):
            pass
        if not details:
            details = [Detail(field="data", message="Not valid for this section.")]
        raise EditRejected(ErrorCode.VALIDATION_ERROR, details[:MAX_DETAILS])
    return edited


def _section_data(draft: dict[str, JsonValue], section_id: str) -> JsonValue:
    """The stored `data` of a section that apply_section_update has already found."""
    content = draft["content"]
    assert isinstance(content, dict)
    sections = content["sections"]
    assert isinstance(sections, list)
    return next(
        s.get("data") for s in sections if isinstance(s, dict) and s.get("id") == section_id
    )


def _update(
    factory: sessionmaker[Session],
    website_id: UUID,
    actor: UUID,
    section_id: str,
    data: dict[str, JsonValue],
    base: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    with factory.begin() as db:
        website = db.scalars(
            select(Website)
            .where(Website.id == website_id, Website.user_id == actor)
            .with_for_update()
        ).one_or_none()
        if website is None:
            raise EditRejected(ErrorCode.NOT_FOUND)
        if website.draft_content is None or website.status not in EDITABLE:
            raise EditRejected(ErrorCode.NOT_READY)
        edited = apply_section_update(website.draft_content, section_id, data)
        # Saved elsewhere since this editor loaded it. Repeating a save is not a conflict.
        if _section_data(website.draft_content, section_id) not in (base, data):
            raise EditRejected(ErrorCode.EDIT_CONFLICT)
        website.draft_content = edited
        website.updated_at = datetime.now(UTC)
        preview: dict[str, JsonValue] = {
            "schemaVersion": edited.get("schemaVersion"),
            "websiteId": str(website_id),
            "profileId": str(website.profile_id),
            "templateId": website.template_id,
            "templateVersion": website.template_version,
            "status": website.status,
            "content": edited.get("content"),
        }
        validator("http/website-preview").validate(preview)
        return preview


MESSAGES = {
    ErrorCode.NOT_FOUND: (404, "Not Found"),
    ErrorCode.NOT_READY: (409, "The website draft cannot be edited right now."),
    ErrorCode.EDIT_CONFLICT: (409, "This section was changed somewhere else."),
    ErrorCode.VALIDATION_ERROR: (422, "Invalid request fields."),
}


@router.put("/internal/websites/{websiteId}/sections/{sectionId}")
async def update_section(
    websiteId: str,
    sectionId: str,
    request: Request,
    actor: Annotated[UUID | None, Depends(_signed_actor)],
) -> JSONResponse:
    if actor is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    try:
        website_id = UUID(websiteId)
    except ValueError:
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")
    if not SECTION_ID.fullmatch(sectionId):
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")
    try:
        update = SectionUpdateRequest.model_validate_json(await request.body())
    except ValidationError:
        return _error(
            request,
            422,
            ErrorCode.VALIDATION_ERROR,
            "Invalid request fields.",
            [Detail(field="data", message="Send objects in `data` and `baseData`.")],
        )

    factory: sessionmaker[Session] = request.app.state.session_factory
    try:
        preview = await run_in_threadpool(
            _update, factory, website_id, actor, sectionId, update.data, update.baseData
        )
    except EditRejected as exc:
        status, message = MESSAGES[exc.code]
        return _error(request, status, exc.code, message, exc.details)
    except (SQLAlchemyError, SchemaValidationError):
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return JSONResponse(preview, headers=NO_STORE)
