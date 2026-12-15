"""Job watchdog: no job stays in a working status forever.

Failure Handling Design §6.4; Core Backend §7a. A job is stuck when
``jobs.status_changed_at`` is older than the threshold of its status. Each job is
handled in its own transaction, with the row locked and the condition checked again,
so a result that arrives at the same time wins or loses cleanly.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from uuid import UUID

from proofolio_contracts.models import ErrorCode, FailureStage
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import Job, JobTask
from core_backend.failures import (
    REQUIRED_SOURCE,
    SOURCE_STAGE_JOB_STATUSES,
    SOURCE_STAGES,
    Aggregate,
    Failure,
    fail_job,
    fail_publishing,
    fail_task,
    run_aggregation,
    start_aggregation_if_ready,
)
from core_backend.logging import log_context
from core_backend.metrics import WATCHDOG_TIMEOUTS

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


def _timeout(stage: FailureStage) -> Failure:
    return Failure.of(ErrorCode.TIMEOUT, stage)


class Watchdog:
    def __init__(
        self,
        factory: sessionmaker[Session],
        aggregate: Aggregate,
        thresholds: Mapping[str, timedelta],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """``thresholds`` maps a job status to how long a job may stay in it."""
        self.factory = factory
        self.aggregate = aggregate
        self.thresholds = dict(thresholds)
        self.clock = clock

    def run(self, stop: threading.Event, interval: float) -> None:
        while not stop.is_set():
            try:
                self.sweep()
            except Exception:
                logger.exception("Watchdog failed", extra={"event": "watchdog.failed"})
            stop.wait(interval)

    def sweep(self) -> None:
        for status, threshold in self.thresholds.items():
            cutoff = self.clock() - threshold
            with self.factory() as db:
                job_ids = db.scalars(
                    select(Job.id)
                    .where(Job.status == status, Job.status_changed_at < cutoff)
                    .order_by(Job.status_changed_at)
                    .limit(BATCH_SIZE)
                ).all()
            for job_id in job_ids:
                try:
                    with log_context(jobId=str(job_id)):
                        self._handle(job_id, status, cutoff)
                except Exception:
                    # One broken job must not protect the others from the watchdog.
                    logger.exception(
                        "Watchdog could not handle a job",
                        extra={"event": "watchdog.failed", "jobId": str(job_id)},
                    )

    def _handle(self, job_id: UUID, status: str, cutoff: datetime) -> None:
        if status in SOURCE_STAGE_JOB_STATUSES:
            self._sources(job_id, status, cutoff)
        elif status == "AGGREGATING":
            self._aggregating(job_id, cutoff)
        elif status == "GENERATING":
            failure = _timeout(FailureStage.WEBSITE_GENERATION)
            with self.factory.begin() as db:
                if _stuck(db, job_id, status, cutoff) is None:
                    return
                fail_job(db, job_id, status, failure, self.clock())
            _log(job_id, status, failure)
        elif status == "PUBLISHING":
            failure = _timeout(FailureStage.WEBSITE_PUBLISHING)
            with self.factory.begin() as db:
                if _stuck(db, job_id, status, cutoff) is None:
                    return
                fail_publishing(db, job_id, failure, self.clock())
            _log(job_id, status, failure)

    def _sources(self, job_id: UUID, status: str, cutoff: datetime) -> None:
        """Time out the pending tasks, then apply the usual terminal-task rules: a
        lost optional source is a warning, a lost CV fails the job."""
        aggregate = False
        with self.factory.begin() as db:
            job = _stuck(db, job_id, status, cutoff)
            if job is None:
                return
            now = self.clock()
            tasks = db.scalars(
                select(JobTask).where(
                    JobTask.job_id == job_id, JobTask.status == "PENDING"
                )
            ).all()
            # CV first: if the job fails, no "built without it" warnings are added.
            for task in sorted(tasks, key=lambda t: t.source_type != REQUIRED_SOURCE):
                failure = _timeout(SOURCE_STAGES[task.source_type])
                fail_task(db, job, task, task.attempt, failure, now)
            aggregate = start_aggregation_if_ready(db, job_id)
            if not aggregate:
                # No-op if the CV already failed the job. Otherwise no required task
                # can complete, and the job must still not hang.
                fail_job(
                    db,
                    job_id,
                    SOURCE_STAGE_JOB_STATUSES,
                    _timeout(FailureStage.CV_EXTRACTION),
                    now,
                )
        _log(job_id, status, None)
        if aggregate:
            run_aggregation(self.aggregate, job_id)

    def _aggregating(self, job_id: UUID, cutoff: datetime) -> None:
        """Run aggregation once more (it is idempotent); if the job is still
        AGGREGATING afterwards, fail it."""
        with self.factory.begin() as db:
            if _stuck(db, job_id, "AGGREGATING", cutoff) is None:
                return
        run_aggregation(self.aggregate, job_id)
        # No aggregation stage exists; generation is the step that never started.
        failure = _timeout(FailureStage.WEBSITE_GENERATION)
        with self.factory.begin() as db:
            failed = fail_job(db, job_id, "AGGREGATING", failure, self.clock())
        if failed:
            _log(job_id, "AGGREGATING", failure)


def _stuck(db: Session, job_id: UUID, status: str, cutoff: datetime) -> Job | None:
    """Lock the job if it is still in ``status`` since before ``cutoff``."""
    return db.scalar(
        select(Job)
        .where(Job.id == job_id, Job.status == status, Job.status_changed_at < cutoff)
        .with_for_update()
    )


def _log(job_id: UUID, status: str, failure: Failure | None) -> None:
    extra = {"event": "watchdog.timeout", "jobId": str(job_id), "status": status}
    if failure is not None:
        extra |= {"stage": failure.stage, "errorCode": failure.code}
    logger.warning("job timed out", extra=extra)
    WATCHDOG_TIMEOUTS.labels(status).inc()
