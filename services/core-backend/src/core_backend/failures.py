"""The internal "mark failed" operations (Failure Handling Design §4.3, §6).

The results consumer, the DLQ listener and the watchdog all change failure state
through these, so the rules live in one place. Every change is a compare-and-set.
Callers lock the job row first and commit.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from proofolio_contracts.models import ErrorCode, FailureStage, JobWarning
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from core_backend.db_models import Job, JobTask
from core_backend.failure_messages import user_message

logger = logging.getLogger(__name__)

# Job states in which source results may still change the job (Failure Handling §6.4).
SOURCE_STAGE_JOB_STATUSES = ("QUEUED", "PROCESSING")
TERMINAL_TASK_STATUSES = frozenset({"COMPLETED", "FAILED"})
REQUIRED_SOURCE = "CV"
SOURCE_STAGES = {
    "CV": FailureStage.CV_EXTRACTION,
    "GITHUB": FailureStage.GITHUB_ANALYSIS,
    "LINKEDIN": FailureStage.LINKEDIN_EXTRACTION,
}

Aggregate = Callable[[UUID], None]


@dataclass(frozen=True)
class Failure:
    code: str
    message: str
    stage: str
    retryable: bool

    @classmethod
    def of(
        cls, code: ErrorCode, stage: FailureStage, retryable: bool = True
    ) -> Failure:
        """A failure carrying Core's own user-safe message for ``code``."""
        return cls(code.value, user_message(code.value), stage.value, retryable)


def set_job(
    db: Session, job_id: UUID, expected: str | Sequence[str], **values: Any
) -> bool:
    """Compare-and-set on the job status (Failure Handling §6.4)."""
    allowed = (expected,) if isinstance(expected, str) else tuple(expected)
    result = db.execute(
        update(Job).where(Job.id == job_id, Job.status.in_(allowed)).values(**values)
    )
    return _rowcount(result) == 1


def fail_job(
    db: Session,
    job_id: UUID,
    expected: str | Sequence[str],
    failure: Failure,
    now: datetime,
    **values: Any,
) -> bool:
    """Move the job to FAILED, setting all failure columns together."""
    return set_job(
        db,
        job_id,
        expected,
        status="FAILED",
        failed_stage=failure.stage,
        error_code=failure.code,
        error_message=failure.message,
        failed_retryable=failure.retryable,
        failed_at=now,
        status_changed_at=now,
        updated_at=now,
        **values,
    )


def fail_publishing(db: Session, job_id: UUID, failure: Failure, now: datetime) -> bool:
    """PUBLISHING -> PREVIEW_READY: the draft is kept and the user may try again.

    The job is not FAILED, so ``failed_at`` stays empty."""
    return set_job(
        db,
        job_id,
        "PUBLISHING",
        status="PREVIEW_READY",
        failed_stage=failure.stage,
        error_code=failure.code,
        error_message=failure.message,
        failed_retryable=failure.retryable,
        status_changed_at=now,
        updated_at=now,
    )


def set_task(db: Session, task_id: UUID, attempt: int, **values: Any) -> bool:
    """Compare-and-set PENDING -> terminal for the current attempt."""
    result = db.execute(
        update(JobTask)
        .where(
            JobTask.id == task_id,
            JobTask.status == "PENDING",
            JobTask.attempt == attempt,
        )
        .values(**values)
    )
    return _rowcount(result) == 1


def fail_task(
    db: Session,
    job: Job,
    task: JobTask,
    attempt: int,
    failure: Failure,
    now: datetime,
) -> bool:
    """Mark a task FAILED; fail the job (CV) or add a warning (optional source)."""
    changed = set_task(
        db,
        task.id,
        attempt,
        status="FAILED",
        error_code=failure.code,
        error_message=failure.message,
        failed_at=now,
    )
    if not changed:
        return False
    if task.source_type == REQUIRED_SOURCE:
        # The CV is required: its failure fails the job (Failure Handling §6.2).
        fail_job(db, job.id, SOURCE_STAGE_JOB_STATUSES, failure, now)
    elif job.status != "FAILED":
        # Optional source: the job continues with a warning (§6.5).
        warning = JobWarning.model_validate(
            {
                "sourceType": task.source_type,
                "errorCode": failure.code,
                "message": failure.message,
            }
        ).model_dump(mode="json")
        job.warnings = [*(job.warnings or []), warning]
        job.updated_at = now
    return True


def start_aggregation_if_ready(db: Session, job_id: UUID) -> bool:
    """When every task is terminal and the CV completed, move the job to AGGREGATING.
    True only for the caller whose compare-and-set changed the row."""
    db.flush()
    tasks: Sequence[tuple[str, str]] = (
        db.execute(
            select(JobTask.source_type, JobTask.status).where(JobTask.job_id == job_id)
        )
        .tuples()
        .all()
    )
    if not tasks or any(status not in TERMINAL_TASK_STATUSES for _, status in tasks):
        return False
    if not any(src == REQUIRED_SOURCE and st == "COMPLETED" for src, st in tasks):
        return False
    now = datetime.now(UTC)
    started = set_job(
        db,
        job_id,
        SOURCE_STAGE_JOB_STATUSES,
        status="AGGREGATING",
        status_changed_at=now,
        updated_at=now,
    )
    if started:
        logger.info(
            "job ready for aggregation",
            extra={"event": "job.aggregating", "jobId": str(job_id)},
        )
    return started


def run_aggregation(aggregate: Aggregate, job_id: UUID) -> None:
    """Run Profile Aggregation after the commit; a failure never propagates."""
    try:
        aggregate(job_id)
    except Exception:
        # Only the caller that moved the job to AGGREGATING runs aggregation, so a
        # redelivery would not retry it; the watchdog re-drives a stuck job (§6.4).
        logger.exception(
            "Profile aggregation failed",
            extra={"event": "aggregation.failed", "jobId": str(job_id)},
        )


def _rowcount(result: Any) -> int:
    return result.rowcount if isinstance(result, CursorResult) else 0
