"""Job status for the progress page (HTTP API Contracts §3.2)."""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from proofolio_contracts.models import (
    FailureStage,
    JobError,
    JobStatus,
    JobStatusResponse,
    JobTask,
    JobWarning,
    SourceType,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from core_backend.auth import db_session, require_user
from core_backend.db_models import Job, User
from core_backend.db_models import JobTask as JobTaskRecord
from core_backend.preview import website_reference

router = APIRouter()
SOURCE_ORDER = [source.value for source in SourceType]


@router.get(
    "/api/jobs/{job_id}",
    response_model=JobStatusResponse,
    response_model_exclude_none=True,
)
def get_job(
    job_id: str,
    request: Request,
    user: Annotated[User, Depends(require_user)],
) -> JobStatusResponse:
    with db_session(request) as db:
        job = owned_job(db, job_id, user.id)
        # A recorded website that no longer exists was deleted by its owner (§3.8).
        if job.website_id is not None:
            websites = website_reference.c
            if not db.scalar(select(websites.id).where(websites.id == job.website_id)):
                raise HTTPException(404)
        return job_status(job, job_tasks(db, job.id))


def owned_job(db: Session, job_id: str, user_id: UUID, *, lock: bool = False) -> Job:
    # Malformed, unknown and foreign ids all look the same, so ids cannot be probed.
    try:
        wanted = UUID(job_id)
    except ValueError:
        raise HTTPException(404) from None
    query = select(Job).where(Job.id == wanted, Job.user_id == user_id)
    if lock:
        query = query.with_for_update()
    job = db.scalar(query)
    if job is None:
        raise HTTPException(404)
    return job


def job_tasks(db: Session, job_id: UUID) -> Sequence[JobTaskRecord]:
    return db.scalars(select(JobTaskRecord).where(JobTaskRecord.job_id == job_id)).all()


def job_status(job: Job, tasks: Sequence[JobTaskRecord]) -> JobStatusResponse:
    error = None
    # A failed publish keeps its error while the job is back in PREVIEW_READY.
    publish_failed = (
        job.status == JobStatus.PREVIEW_READY
        and job.failed_stage == FailureStage.WEBSITE_PUBLISHING
    )
    if job.status == JobStatus.FAILED or publish_failed:
        error = JobError.model_validate(
            {
                "code": job.error_code,
                "message": job.error_message,
                "stage": job.failed_stage,
                "retryable": job.failed_retryable,
            }
        )
    published = job.status == JobStatus.PUBLISHED
    return JobStatusResponse(
        jobId=str(job.id),
        status=JobStatus(job.status),
        tasks=[
            JobTask.model_validate(
                {
                    "taskId": str(task.id),
                    "sourceType": task.source_type,
                    "status": task.status,
                }
            )
            for task in sorted(tasks, key=lambda t: SOURCE_ORDER.index(t.source_type))
        ],
        warnings=[JobWarning.model_validate(item) for item in job.warnings],
        websiteId=str(job.website_id) if job.website_id else None,
        slug=job.slug if published else None,
        url=job.published_url if published else None,
        error=error,
    )
