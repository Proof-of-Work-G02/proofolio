"""Short PostgreSQL transactions for claiming and completing website generation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import ceil
from uuid import UUID, uuid4

from proofolio_contracts.models import ErrorCode, ProfileReady, WebsiteStatus
from pydantic import JsonValue
from sqlalchemy import DateTime, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from website_service.db_models import DeletedProfile, Website, WebsiteOutbox, core_profiles
from website_service.validation import validator

LEASE_DURATION = timedelta(minutes=15)
# A shorter lease marks a retry reservation without introducing a worker token
# before a message is available. Owned leases always use LEASE_DURATION.
RETRY_RESERVATION_DURATION = timedelta(minutes=5)
RESULTS_QUEUE = "processing-results"


class RejectedProfile(Exception):
    """The event's profile, job and owner do not match a Core profile."""


@dataclass(frozen=True)
class Lease:
    website_id: UUID
    expires_at: datetime


@dataclass(frozen=True)
class Claim:
    lease: Lease
    profile_data: dict[str, JsonValue]


@dataclass(frozen=True)
class GeneratedDraft:
    template_version: str
    content: dict[str, JsonValue]


def _database_time(db: Session) -> datetime:
    # Read wall-clock time after acquiring the row lock, even if it blocked.
    now = db.scalar(select(func.clock_timestamp(type_=DateTime(timezone=True))))
    assert isinstance(now, datetime)
    return now.astimezone(UTC)


def _retry_reserved(website: Website) -> bool:
    expires_at = website.generation_lease_expires_at
    return (
        expires_at is not None
        and expires_at.astimezone(UTC) - website.updated_at.astimezone(UTC)
        == RETRY_RESERVATION_DURATION
    )


class GenerationStore:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self.factory = factory

    def reset_failed(self, website_id: UUID, actor: UUID) -> ErrorCode | None:
        with self.factory.begin() as db:
            website = db.scalar(
                select(Website)
                .where(Website.id == website_id, Website.user_id == actor)
                .with_for_update()
            )
            if website is None:
                return ErrorCode.NOT_FOUND
            if website.status != WebsiteStatus.GENERATION_FAILED:
                return ErrorCode.JOB_NOT_RETRYABLE

            now = _database_time(db)
            website.status = WebsiteStatus.GENERATING
            website.error_code = website.error_message = None
            website.generation_lease_expires_at = now + RETRY_RESERVATION_DURATION
            website.updated_at = now
        return None

    def claim(self, event: ProfileReady) -> Claim | int | None:
        """Return ownership, seconds to defer, or None for a completed delivery."""
        profile_id = UUID(event.profileId)
        user_id = UUID(event.userId)
        job_id = UUID(event.jobId)
        with self.factory.begin() as db:
            profile = db.scalar(
                select(core_profiles.c.profile_data).where(
                    core_profiles.c.id == profile_id,
                    core_profiles.c.user_id == user_id,
                    core_profiles.c.job_id == job_id,
                )
            )
            if profile is None:
                raise RejectedProfile

            new_website = db.execute(
                insert(Website)
                .values(
                    profile_id=profile_id,
                    user_id=user_id,
                    template_id=event.templateId,
                    status=WebsiteStatus.GENERATING,
                    generation_lease_expires_at=func.clock_timestamp() + LEASE_DURATION,
                )
                .on_conflict_do_nothing(index_elements=[Website.profile_id])
                .returning(Website.id, Website.generation_lease_expires_at)
            ).one_or_none()
            if new_website is not None:
                website_id, expires_at = new_website
                # Checked after the insert, which waits for a delete still in progress.
                if db.get(DeletedProfile, profile_id) is not None:
                    db.delete(db.get_one(Website, website_id))
                    return None
                assert expires_at is not None
                return Claim(Lease(website_id, expires_at), profile)

            website = db.scalars(
                select(Website).where(Website.profile_id == profile_id).with_for_update()
            ).one_or_none()
            if website is None:  # deleted while this delivery waited for the row
                return None
            if website.user_id != user_id:
                raise RejectedProfile
            if website.status != WebsiteStatus.GENERATING:
                return None

            now = _database_time(db)
            expires_at = website.generation_lease_expires_at
            if expires_at is not None:
                if _retry_reserved(website):
                    # Ignore messages published by Core before the signed reset.
                    # The retry relay timestamps its message after reset commits.
                    if event.occurredAt < website.updated_at.astimezone(UTC):
                        return None
                elif expires_at > now:
                    return ceil((expires_at - now).total_seconds())

            expires_at = now + LEASE_DURATION
            website.generation_lease_expires_at = expires_at
            website.template_id = event.templateId
            website.updated_at = now
            return Claim(Lease(website.id, expires_at), profile)

    def renew(self, lease: Lease) -> Lease | None:
        with self.factory.begin() as db:
            website = self._lock_website(db, lease)
            now = _database_time(db)
            if website is None or lease.expires_at <= now:
                return None
            expires_at = now + LEASE_DURATION
            website.generation_lease_expires_at = expires_at
            website.updated_at = now
            return Lease(lease.website_id, expires_at)

    def finish(
        self,
        lease: Lease,
        event: ProfileReady,
        result: GeneratedDraft | ErrorCode,
    ) -> bool:
        with self.factory.begin() as db:
            website = self._lock_website(db, lease)
            now = _database_time(db)
            if website is None or lease.expires_at <= now:
                return False

            payload: dict[str, JsonValue] = {
                "schemaVersion": 1,
                "eventId": str(uuid4()),
                "occurredAt": now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                "jobId": event.jobId,
                "userId": event.userId,
                "profileId": event.profileId,
                "websiteId": str(lease.website_id),
            }
            if isinstance(result, ErrorCode):
                event_type = "website.failed"
                website.status = WebsiteStatus.GENERATION_FAILED
                website.error_code = result
                website.error_message = (
                    "We could not generate a valid website draft."
                    if result == ErrorCode.AI_OUTPUT_INVALID
                    else "Website generation failed. Please try again."
                )
                payload.update(
                    stage="WEBSITE_GENERATION",
                    errorCode=result,
                    errorMessage=website.error_message,
                    retryable=True,
                    attempts=1,
                )
            else:
                event_type = "website.generated"
                website.status = WebsiteStatus.PREVIEW_READY
                website.draft_content = result.content
                website.template_id = event.templateId
                website.template_version = result.template_version
                website.error_code = None
                website.error_message = None
                payload["status"] = WebsiteStatus.PREVIEW_READY

            website.generation_lease_expires_at = None
            website.updated_at = now
            payload["event"] = event_type
            validator(f"events/{event_type}").validate(payload)
            db.add(WebsiteOutbox(queue=RESULTS_QUEUE, event_type=event_type, payload=payload))
        return True

    @staticmethod
    def _lock_website(db: Session, lease: Lease) -> Website | None:
        # A renewal replaces the expiry token, and a reclaim replaces it after expiry.
        website = db.scalar(
            select(Website)
            .where(
                Website.id == lease.website_id,
                Website.status == WebsiteStatus.GENERATING,
                Website.generation_lease_expires_at == lease.expires_at,
            )
            .with_for_update()
        )
        if website is None or _retry_reserved(website):
            return None
        return website
