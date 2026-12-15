"""Restart the failed stage of an owned job (BE-24)."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from proofolio_contracts.models import (
    ErrorCode,
    FailureStage,
    JobStatus,
    JobStatusResponse,
)
from sqlalchemy import DateTime, func, select
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse

from core_backend.aggregation import PROFILE_READY_QUEUE, enqueue_profile_ready
from core_backend.auth import require_user, session_factory
from core_backend.config import Settings
from core_backend.db_models import CoreOutbox, Job, JobTask, Profile, User
from core_backend.errors import error_response
from core_backend.failures import SOURCE_STAGES
from core_backend.jobs import job_status, job_tasks, owned_job
from core_backend.orchestration import (
    EXTRACTION_REQUESTS,
    _event_validator,
    enqueue_extraction,
)
from core_backend.preview import website_reference, website_request


router = APIRouter()
# This is a Core outbox routing key. Only the normal profile.ready event reaches SQS.
GENERATION_RETRY_QUEUE = "website-generation-retry"


class RetryUnavailable(Exception):
    """The job has no supported, retryable failed stage."""


@router.post(
    "/api/jobs/{job_id}/retry",
    status_code=202,
    response_model=JobStatusResponse,
    response_model_exclude_none=True,
)
def retry_job(
    job_id: str, request: Request, user: Annotated[User, Depends(require_user)]
) -> JobStatusResponse | JSONResponse:
    try:
        with session_factory(request.app).begin() as db:
            job = owned_job(db, job_id, user.id, lock=True)
            if job.status != JobStatus.FAILED or job.failed_retryable is not True:
                raise RetryUnavailable
            tasks = job_tasks(db, job.id)
            now = datetime.now(UTC)
            if job.failed_stage in SOURCE_STAGES.values():
                _retry_extraction(
                    db, job, [task for task in tasks if task.status == "FAILED"]
                )
                job.status = JobStatus.PROCESSING
            elif job.failed_stage == FailureStage.WEBSITE_GENERATION:
                _queue_generation_retry(db, job, now)
                job.status = JobStatus.GENERATING
            else:
                raise RetryUnavailable

            job.error_code = job.error_message = job.failed_stage = None
            job.failed_at = job.failed_retryable = None
            job.status_changed_at = job.updated_at = now
            return job_status(job, tasks)
    except RetryUnavailable:
        return error_response(
            409, ErrorCode.JOB_NOT_RETRYABLE, "This job cannot be retried."
        )


def _retry_extraction(db: Session, job: Job, failed: list[JobTask]) -> None:
    if not failed:
        raise RetryUnavailable

    for task in failed:
        _, event_type, _, field = EXTRACTION_REQUESTS[task.source_type]
        # Core retains the request inputs in its outbox, including sent rows.
        source = db.scalar(
            select(CoreOutbox.payload[field].as_string())
            .where(
                CoreOutbox.event_type == event_type,
                CoreOutbox.payload["jobId"].as_string() == str(job.id),
                CoreOutbox.payload["taskId"].as_string() == str(task.id),
                CoreOutbox.payload["userId"].as_string() == str(job.user_id),
            )
            .order_by(CoreOutbox.created_at.desc(), CoreOutbox.id.desc())
            .limit(1)
        )
        if not source:
            raise RetryUnavailable
        task.status = "PENDING"
        task.attempt += 1
        task.error_code = task.error_message = None
        task.failed_at = task.completed_at = None
        enqueue_extraction(db, job, task, source)

    restarted = {task.source_type for task in failed}
    job.warnings = [
        item for item in job.warnings if item["sourceType"] not in restarted
    ]


def _queue_generation_retry(db: Session, job: Job, now: datetime) -> None:
    profile_id = db.scalar(
        select(Profile.id).where(
            Profile.job_id == job.id, Profile.user_id == job.user_id
        )
    )
    if profile_id is None:
        raise RetryUnavailable
    website_id = db.scalar(
        select(website_reference.c.id).where(
            website_reference.c.profile_id == profile_id,
            website_reference.c.user_id == job.user_id,
        )
    )
    if website_id is None or job.website_id not in (None, website_id):
        raise RetryUnavailable
    job.website_id = website_id
    enqueue_profile_ready(db, job, profile_id, now, queue=GENERATION_RETRY_QUEUE)


def prepare_generation_retry(db: Session, row: CoreOutbox, settings: Settings) -> bool:
    """Commit the Website reset before making the outbox row eligible for SQS."""
    if row.queue != GENERATION_RETRY_QUEUE:
        return True

    job = db.get_one(Job, UUID(str(row.payload["jobId"])), with_for_update=True)
    accepted_at = datetime.fromisoformat(str(row.payload["occurredAt"]))
    if job.status != JobStatus.GENERATING or job.status_changed_at != accepted_at:
        # The job has advanced. Retire this intent without resetting the website.
        row.sent_at = datetime.now(UTC)
        return False

    assert job.website_id is not None
    path = f"/internal/websites/{job.website_id}/retry-generation"
    response = website_request(settings, job.user_id, "POST", path)
    # A reset may have committed even if the response or our local commit was lost.
    # This row cannot have sent profile.ready before the queue change commits.
    already_reset = (
        response.status_code == 409
        and response.json().get("error", {}).get("code") == ErrorCode.JOB_NOT_RETRYABLE
    )
    if response.status_code != 200 and not already_reset:
        raise RuntimeError(
            f"Website generation reset returned HTTP {response.status_code}"
        )

    # Both services use the same PostgreSQL clock. Older profile.ready deliveries
    # cannot consume the Website Service's reservation.
    now = db.scalar(select(func.clock_timestamp(type_=DateTime(timezone=True))))
    assert isinstance(now, datetime)
    occurred_at = now.astimezone(UTC).isoformat().replace("+00:00", "Z")
    payload = {**row.payload, "occurredAt": occurred_at}
    _event_validator("profile.ready").validate(payload)
    row.payload = payload
    row.queue = PROFILE_READY_QUEUE
    return False
