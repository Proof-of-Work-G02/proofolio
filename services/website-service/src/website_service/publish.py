"""Authenticate publication requests and reserve an address transactionally."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from jsonschema import ValidationError as SchemaValidationError
from proofolio_contracts.models import Detail, ErrorCode, PublishRequest, WebsiteStatus
from psycopg.errors import UniqueViolation
from pydantic import JsonValue, ValidationError
from sqlalchemy import and_, or_, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from website_service.db_models import Website, WebsiteOutbox, core_profiles
from website_service.preview import NO_STORE, _error, _signed_actor
from website_service.slugs import RESERVED_SLUGS
from website_service.validation import validator

router = APIRouter()
PUBLISH_QUEUE = "website-publishing"
PUBLISH_EVENT = "website.publish.requested"
ERRORS = {
    ErrorCode.NOT_FOUND: (404, "Not Found"),
    ErrorCode.NOT_READY: (409, "The website is not ready to start publishing."),
    ErrorCode.SLUG_TAKEN: (409, "The requested subdomain is unavailable."),
    ErrorCode.SLUG_CONFLICT: (409, "A published website's slug cannot be changed."),
}


class PublishRejected(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code


def _response(website: Website, slug: str) -> tuple[int, dict[str, JsonValue]]:
    published = website.status == WebsiteStatus.PUBLISHED
    status = WebsiteStatus.PUBLISHED if published else WebsiteStatus.PUBLISHING
    body: dict[str, JsonValue] = {"websiteId": str(website.id), "slug": slug, "status": status}
    if published:
        body["url"] = website.published_url
    validator("http/publish-response").validate(body)
    return (200 if published else 202), body


def _publish(
    factory: sessionmaker[Session], website_id: UUID, actor: UUID, slug: str
) -> tuple[int, dict[str, JsonValue]]:
    with factory.begin() as db:
        # Lock candidate rows in one order. The UNIQUE constraint also covers two
        # transactions competing for a slug that has no row to lock yet.
        candidates = db.scalars(
            select(Website)
            .where(
                or_(and_(Website.id == website_id, Website.user_id == actor), Website.slug == slug)
            )
            .order_by(Website.id)
            .with_for_update()
        ).all()
        website = next((row for row in candidates if row.id == website_id), None)
        if website is None or website.user_id != actor:
            raise PublishRejected(ErrorCode.NOT_FOUND)
        if website.status == WebsiteStatus.PUBLISHED:
            if website.slug != slug:
                raise PublishRejected(ErrorCode.SLUG_CONFLICT)
            return _response(website, slug)
        if website.status == WebsiteStatus.PUBLISHING and website.slug == slug:
            return _response(website, slug)
        if website.status == WebsiteStatus.UNPUBLISHED:
            raise PublishRejected(ErrorCode.SLUG_CONFLICT)
        # Published once, then unpublished: the address cannot be renamed.
        if website.published_url is not None and website.slug != slug:
            raise PublishRejected(ErrorCode.SLUG_CONFLICT)
        if website.draft_content is None or website.status not in {
            WebsiteStatus.PREVIEW_READY,
            WebsiteStatus.PUBLISH_FAILED,
        }:
            raise PublishRejected(ErrorCode.NOT_READY)

        holder = next((row for row in candidates if row.slug == slug and row != website), None)
        if holder is not None and (
            holder.user_id != actor
            or holder.created_at >= website.created_at
            or holder.status == WebsiteStatus.PUBLISHING
        ):
            raise PublishRejected(ErrorCode.SLUG_TAKEN)

        job_id = db.scalar(
            select(core_profiles.c.job_id).where(
                core_profiles.c.id == website.profile_id, core_profiles.c.user_id == actor
            )
        )
        if job_id is None:
            raise PublishRejected(ErrorCode.NOT_FOUND)
        transitioned = db.scalar(
            text("SELECT core.begin_website_publish(:job_id, :actor, :website_id)"),
            {"job_id": job_id, "actor": actor, "website_id": website_id},
        )
        if transitioned is not True:
            raise PublishRejected(ErrorCode.NOT_READY)

        now = datetime.now(UTC)
        if holder is not None:
            holder.slug = None
            if holder.status != WebsiteStatus.PUBLISHED and holder.published_url is not None:
                holder.published_url = None  # an unpublished draft stays editable
            else:
                holder.status = WebsiteStatus.UNPUBLISHED
            holder.updated_at = now
            # Release the old row first for the non-deferrable UNIQUE constraint.
            db.flush()
        website.slug = slug
        website.status = WebsiteStatus.PUBLISHING
        website.updated_at = now
        website.error_code = None
        website.error_message = None
        event: dict[str, JsonValue] = {
            "schemaVersion": 1,
            "event": PUBLISH_EVENT,
            "eventId": str(uuid4()),
            "occurredAt": now.isoformat().replace("+00:00", "Z"),
            "jobId": str(job_id),
            "websiteId": str(website_id),
            "userId": str(actor),
            "slug": slug,
        }
        validator(f"events/{PUBLISH_EVENT}").validate(event)
        db.add(WebsiteOutbox(queue=PUBLISH_QUEUE, event_type=PUBLISH_EVENT, payload=event))
        return _response(website, slug)


def _invalid_slug(request: Request, message: str) -> JSONResponse:
    return _error(
        request,
        422,
        ErrorCode.VALIDATION_ERROR,
        "Invalid request fields.",
        [Detail(field="slug", message=message)],
    )


@router.post("/internal/websites/{websiteId}/publish")
async def publish_website(
    websiteId: str,
    request: Request,
    actor: Annotated[UUID | None, Depends(_signed_actor)],
) -> JSONResponse:
    if actor is None:
        return _error(request, 401, ErrorCode.UNAUTHENTICATED, "Unauthorized")
    try:
        website_id = UUID(websiteId)
    except ValueError:
        return _error(request, 404, ErrorCode.NOT_FOUND, "Not Found")
    try:
        slug = PublishRequest.model_validate_json(await request.body()).slug
    except ValidationError:
        return _invalid_slug(
            request,
            "Use 1 to 63 lowercase ASCII letters, digits, or hyphens. "
            "Start and end with a letter or digit.",
        )
    if slug in RESERVED_SLUGS:
        return _invalid_slug(request, "This subdomain is reserved. Choose another slug.")

    factory: sessionmaker[Session] = request.app.state.session_factory
    try:
        status, response = await run_in_threadpool(_publish, factory, website_id, actor, slug)
    except PublishRejected as exc:
        status, message = ERRORS[exc.code]
        return _error(request, status, exc.code, message)
    except IntegrityError as exc:
        if (
            isinstance(exc.orig, UniqueViolation)
            and exc.orig.diag.constraint_name == "uq_websites_slug"
        ):
            status, message = ERRORS[ErrorCode.SLUG_TAKEN]
            return _error(request, status, ErrorCode.SLUG_TAKEN, message)
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    except (SQLAlchemyError, SchemaValidationError):
        return _error(request, 500, ErrorCode.INTERNAL_ERROR, "Internal server error.")
    return JSONResponse(response, status_code=status, headers=NO_STORE)
