"""Consume processing-results and move tasks and jobs forward (BE-14, BE-18).

SQS Event Contracts §5.1-§5.2 and §6.2, §6.4; Failure Handling Design §6-§7;
Core Backend §7a.

The job row is locked for every result, so results for one job are applied one at a
time and the "all tasks terminal" check cannot race. Every status change is still a
compare-and-set; zero changed rows means a duplicate or stale event, which is
acknowledged without side effects.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

import boto3
from botocore.config import Config
from jsonschema import ValidationError as SchemaValidationError
from proofolio_contracts.models import (
    ErrorCode,
    FailureStage,
    JobWarning,
    ProcessingCompleted,
    ProcessingFailed,
    WebsiteGenerated,
    WebsitePublished,
)
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker

from core_backend.config import Settings
from core_backend.db_models import ExtractionResult, Job, JobTask, Profile
from core_backend.orchestration import _event_validator, _schema_validator

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

logger = logging.getLogger(__name__)

# Job states in which source results may still change the job (Failure Handling §6.4).
SOURCE_STAGE_JOB_STATUSES = ("QUEUED", "PROCESSING")
TERMINAL_TASK_STATUSES = frozenset({"COMPLETED", "FAILED"})
REQUIRED_SOURCE = "CV"

RESULT_SCHEMAS = {
    "CV": "cv-result",
    "GITHUB": "github-result",
    "LINKEDIN": "linkedin-result",
}
SOURCE_STAGES = {
    "CV": FailureStage.CV_EXTRACTION,
    "GITHUB": FailureStage.GITHUB_ANALYSIS,
    "LINKEDIN": FailureStage.LINKEDIN_EXTRACTION,
}
# User-safe messages for a result file that Core cannot accept (no model output).
INVALID_RESULT_MESSAGES = {
    "CV": "We could not read the information extracted from your CV.",
    "GITHUB": "We could not read the information extracted from your GitHub profile.",
    "LINKEDIN": (
        "We could not read the information extracted from your LinkedIn profile."
    ),
}

Aggregate = Callable[[UUID], None]
Event = ProcessingCompleted | ProcessingFailed | WebsiteGenerated | WebsitePublished


class Outcome(StrEnum):
    APPLIED = "applied"  # state changed
    IGNORED = "ignored"  # duplicate, stale or late: acknowledged, nothing changed


class LeaveForDlq(Exception):
    """The message must not be acknowledged: it is redelivered and, after
    maxReceiveCount, moved to processing-results-dlq (SQS Event Contracts §8.5)."""


class ResultStore(Protocol):
    def read(self, key: str) -> bytes: ...


class S3ResultStore:
    def __init__(self, client: S3Client, bucket: str) -> None:
        self.client = client
        self.bucket = bucket

    def read(self, key: str) -> bytes:
        # Errors propagate: the message is left for redelivery (transient).
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        return body.read()


def s3_result_store(settings: Settings) -> S3ResultStore:
    client = boto3.client(
        "s3",
        region_name=settings.aws_region,
        endpoint_url=str(settings.aws_endpoint_url_s3)
        if settings.aws_endpoint_url_s3
        else None,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=(
            settings.s3_secret_access_key.get_secret_value()
            if settings.s3_secret_access_key
            else None
        ),
        # Failure Handling §4.1: 3 attempts per external call.
        config=Config(
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 3, "mode": "standard"},
            s3={"addressing_style": "path"},
        ),
    )
    return S3ResultStore(client, settings.s3_bucket_extraction_results)


def aggregation_not_available(job_id: UUID) -> None:
    """Default when no aggregator is given; the app wires ProfileAggregator (BE-15)."""
    logger.warning(
        "Profile aggregation is not implemented yet (BE-15)",
        extra={"event": "aggregation.pending", "jobId": str(job_id)},
    )


@dataclass(frozen=True)
class _Failure:
    code: str
    message: str
    stage: str
    retryable: bool


class ProcessingResultsHandler:
    """Apply one processing.completed, processing.failed, website.generated or
    website.published message."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        store: ResultStore,
        aggregate: Aggregate = aggregation_not_available,
    ) -> None:
        self.factory = factory
        self.store = store
        self.aggregate = aggregate

    def handle(self, body: str) -> Outcome:
        """Return the outcome (the message is then deleted) or raise. ``LeaveForDlq``
        and any other exception leave the message on the queue."""
        event = _parse(body)
        if isinstance(event, ProcessingCompleted):
            return self._completed(event)
        if isinstance(event, ProcessingFailed):
            return self._failed(event)
        if isinstance(event, WebsiteGenerated):
            return self._generated(event)
        # The URL exactly as sent (schema-checked); pydantic's AnyUrl would add a "/".
        return self._published(event, str(json.loads(body)["url"]))

    # -- processing.completed ----------------------------------------------------------

    def _completed(self, event: ProcessingCompleted) -> Outcome:
        job_id, task_id = _ids(event.jobId, event.taskId)
        attempt = event.attempt or 1
        # Cheap check first, so duplicates never touch S3.
        with self.factory.begin() as db:
            job, task = _job_and_task(db, job_id, task_id, event.sourceType.value)
            if _ignored(job, task, attempt, event):
                return Outcome.IGNORED

        data, failure = self._read_result(event)

        aggregate = False
        with self.factory.begin() as db:
            job, task = _job_and_task(
                db, job_id, task_id, event.sourceType.value, lock=True
            )
            if _ignored(job, task, attempt, event):
                return Outcome.IGNORED
            now = datetime.now(UTC)
            if failure is None:
                if not _set_task(
                    db, task_id, attempt, status="COMPLETED", completed_at=now
                ):
                    return Outcome.IGNORED
                existing = db.scalar(
                    select(ExtractionResult.id).where(
                        ExtractionResult.job_task_id == task_id
                    )
                )
                if existing is None:
                    # S3 stays the source of truth; result_data is the validated copy.
                    db.add(
                        ExtractionResult(
                            job_task_id=task_id,
                            source_type=task.source_type,
                            result_s3_key=event.resultS3Key,
                            result_data=data,
                        )
                    )
                _log("task completed", event, attempt)
            else:
                if not self._fail_task(db, job, task, attempt, failure, now):
                    return Outcome.IGNORED
                _log("result rejected", event, attempt, errorCode=failure.code)
            aggregate = (
                job.status in SOURCE_STAGE_JOB_STATUSES
                and _start_aggregation_if_ready(db, job_id)
            )
        self._after_commit(job_id, aggregate)
        return Outcome.APPLIED

    def _read_result(
        self, event: ProcessingCompleted
    ) -> tuple[dict[str, Any] | None, _Failure | None]:
        source = event.sourceType.value
        invalid = _Failure(
            code=ErrorCode.AI_OUTPUT_INVALID.value,
            message=INVALID_RESULT_MESSAGES[source],
            stage=SOURCE_STAGES[source].value,
            retryable=True,
        )
        raw = self.store.read(event.resultS3Key)
        try:
            data = json.loads(raw)
            _schema_validator("extraction", RESULT_SCHEMAS[source]).validate(data)
        except (ValueError, SchemaValidationError):
            return None, invalid
        # The file must describe the task the event is about.
        if data.get("jobId") != event.jobId or data.get("taskId") != event.taskId:
            return None, invalid
        return data, None

    # -- processing.failed -------------------------------------------------------------

    def _failed(self, event: ProcessingFailed) -> Outcome:
        job_id, task_id = _ids(event.jobId, event.taskId)
        attempt = event.attempt or 1
        failure = _Failure(
            code=event.errorCode.value,
            message=event.errorMessage,
            stage=event.stage.value,
            retryable=event.retryable,
        )
        with self.factory.begin() as db:
            job, task = _job_and_task(
                db, job_id, task_id, event.sourceType.value, lock=True
            )
            if str(job.user_id) != event.userId:
                raise LeaveForDlq("userId does not own the job")
            if _ignored(job, task, attempt, event):
                return Outcome.IGNORED
            if not self._fail_task(db, job, task, attempt, failure, datetime.now(UTC)):
                return Outcome.IGNORED
            # job_tasks has no column for the producer's `attempts`; it is logged.
            _log(
                "task failed",
                event,
                attempt,
                errorCode=failure.code,
                stage=failure.stage,
                attempts=event.attempts,
            )
            aggregate = (
                job.status in SOURCE_STAGE_JOB_STATUSES
                and _start_aggregation_if_ready(db, job_id)
            )
        self._after_commit(job_id, aggregate)
        return Outcome.APPLIED

    # -- shared ------------------------------------------------------------------------

    def _fail_task(
        self,
        db: Session,
        job: Job,
        task: JobTask,
        attempt: int,
        failure: _Failure,
        now: datetime,
    ) -> bool:
        changed = _set_task(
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
            db.execute(
                update(Job)
                .where(Job.id == job.id, Job.status.in_(SOURCE_STAGE_JOB_STATUSES))
                .values(
                    status="FAILED",
                    failed_stage=failure.stage,
                    error_code=failure.code,
                    error_message=failure.message,
                    failed_retryable=failure.retryable,
                    failed_at=now,
                    status_changed_at=now,
                    updated_at=now,
                )
            )
        else:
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

    def _after_commit(self, job_id: UUID, aggregate: bool) -> None:
        if not aggregate:
            return
        try:
            self.aggregate(job_id)
        except Exception:
            # Only the caller that moved the job to AGGREGATING runs aggregation, so a
            # redelivery would not retry it; the watchdog fails a stuck job (§6.4).
            logger.exception(
                "Profile aggregation failed",
                extra={"event": "aggregation.failed", "jobId": str(job_id)},
            )

    # -- website.generated / website.published (BE-18) -------------------------------

    def _generated(self, event: WebsiteGenerated) -> Outcome:
        """GENERATING -> PREVIEW_READY, recording the website id."""
        job_id, website_id = _uuid(event.jobId), _uuid(event.websiteId)
        with self.factory.begin() as db:
            job = _owned_job(db, job_id, event.userId)
            if job.website_id is not None and job.website_id != website_id:
                raise LeaveForDlq("website does not belong to the job")
            profile = db.scalar(
                select(Profile.id).where(
                    Profile.id == _uuid(event.profileId), Profile.job_id == job_id
                )
            )
            if profile is None:
                raise LeaveForDlq("profile does not belong to the job")
            now = datetime.now(UTC)
            changed = _set_job(
                db,
                job_id,
                "GENERATING",
                status="PREVIEW_READY",
                website_id=website_id,
                status_changed_at=now,
                updated_at=now,
            )
            if not changed:
                _log_website(f"event ignored: job is {job.status}", event, ignored=True)
                return Outcome.IGNORED
        _log_website("job ready for preview", event)
        return Outcome.APPLIED

    def _published(self, event: WebsitePublished, url: str) -> Outcome:
        """PUBLISHING -> PUBLISHED, recording the slug and public URL."""
        job_id, website_id = _uuid(event.jobId), _uuid(event.websiteId)
        with self.factory.begin() as db:
            job = _owned_job(db, job_id, event.userId)
            if job.website_id != website_id:
                raise LeaveForDlq("website does not belong to the job")
            now = datetime.now(UTC)
            if job.status == "FAILED":
                # Failure Handling §7.4: a website that really was published is
                # recorded, but FAILED -> PUBLISHED is not an allowed transition.
                if job.slug == event.slug and job.published_url == url:
                    _log_website("event ignored: already recorded", event, ignored=True)
                    return Outcome.IGNORED
                _set_job(
                    db,
                    job_id,
                    "FAILED",
                    slug=event.slug,
                    published_url=url,
                    updated_at=now,
                )
                _log_website("published website recorded on failed job", event)
                return Outcome.APPLIED
            changed = _set_job(
                db,
                job_id,
                "PUBLISHING",
                status="PUBLISHED",
                slug=event.slug,
                published_url=url,
                status_changed_at=now,
                updated_at=now,
            )
            if not changed:
                _log_website(f"event ignored: job is {job.status}", event, ignored=True)
                return Outcome.IGNORED
        _log_website("job published", event)
        return Outcome.APPLIED


def _parse(body: str) -> Event:
    try:
        data = json.loads(body)
    except (ValueError, TypeError) as err:
        raise LeaveForDlq("body is not JSON") from err
    if not isinstance(data, dict):
        raise LeaveForDlq("body is not a JSON object")
    models: dict[str, type[Event]] = {
        "processing.completed": ProcessingCompleted,
        "processing.failed": ProcessingFailed,
        "website.generated": WebsiteGenerated,
        "website.published": WebsitePublished,
    }
    name = data.get("event")
    model = models.get(name) if isinstance(name, str) else None
    if model is None or not isinstance(name, str):
        # website.failed is not handled yet: it is left for the DLQ.
        raise LeaveForDlq(f"no handler for event {name!r}")
    try:
        _event_validator(name).validate(data)
        return model.model_validate(data)
    except (SchemaValidationError, ValidationError) as err:
        raise LeaveForDlq(f"{name} fails its schema") from err


def _ids(job_id: str, task_id: str) -> tuple[UUID, UUID]:
    try:
        return UUID(job_id), UUID(task_id)
    except ValueError as err:
        # Core only issues UUIDs, so this cannot match any job or task.
        raise LeaveForDlq("unknown jobId or taskId") from err


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as err:
        # Core and the Website Service only issue UUIDs.
        raise LeaveForDlq("unknown identifier") from err


def _owned_job(db: Session, job_id: UUID, user_id: str) -> Job:
    """Lock the job; an unknown job or another user's job goes to the DLQ (§7.4)."""
    job = db.get(Job, job_id, with_for_update=True)
    if job is None:
        raise LeaveForDlq("unknown jobId")
    if str(job.user_id) != user_id:
        raise LeaveForDlq("userId does not own the job")
    return job


def _set_job(db: Session, job_id: UUID, expected: str, **values: Any) -> bool:
    """Compare-and-set on the job status (Failure Handling §6.4)."""
    result = db.execute(
        update(Job).where(Job.id == job_id, Job.status == expected).values(**values)
    )
    return _rowcount(result) == 1


def _job_and_task(
    db: Session, job_id: UUID, task_id: UUID, source_type: str, *, lock: bool = False
) -> tuple[Job, JobTask]:
    job = db.get(Job, job_id, with_for_update=lock)
    task = db.get(JobTask, task_id)
    if job is None or task is None:
        raise LeaveForDlq("unknown jobId or taskId")
    if task.job_id != job.id or task.source_type != source_type:
        raise LeaveForDlq("task does not belong to the job")
    return job, task


def _ignored(
    job: Job, task: JobTask, attempt: int, event: ProcessingCompleted | ProcessingFailed
) -> bool:
    reason = None
    if attempt != task.attempt:
        reason = "stale attempt" if attempt < task.attempt else "future attempt"
    elif job.status == "FAILED" and not (
        job.failed_stage == FailureStage.CV_EXTRACTION
        and job.failed_retryable is True
        and task.source_type != REQUIRED_SOURCE
    ):
        reason = "job already failed"
    elif task.status != "PENDING":
        reason = f"task already {task.status}"
    if reason is None:
        return False
    _log(f"event ignored: {reason}", event, attempt, outcome=Outcome.IGNORED.value)
    return True


def _set_task(db: Session, task_id: UUID, attempt: int, **values: Any) -> bool:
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


def _start_aggregation_if_ready(db: Session, job_id: UUID) -> bool:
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
    result = db.execute(
        update(Job)
        .where(Job.id == job_id, Job.status.in_(SOURCE_STAGE_JOB_STATUSES))
        .values(status="AGGREGATING", status_changed_at=now, updated_at=now)
    )
    started = _rowcount(result) == 1
    if started:
        logger.info(
            "job ready for aggregation",
            extra={"event": "job.aggregating", "jobId": str(job_id)},
        )
    return started


def _rowcount(result: Any) -> int:
    return result.rowcount if isinstance(result, CursorResult) else 0


def _log(
    message: str,
    event: ProcessingCompleted | ProcessingFailed,
    attempt: int,
    **extra: Any,
) -> None:
    logger.info(
        message,
        extra={
            "event": event.event,
            "eventId": str(event.eventId),
            "jobId": event.jobId,
            "taskId": event.taskId,
            "attempt": attempt,
            **extra,
        },
    )


def _log_website(
    message: str, event: WebsiteGenerated | WebsitePublished, *, ignored: bool = False
) -> None:
    extra: dict[str, Any] = {
        "event": event.event,
        "eventId": str(event.eventId),
        "jobId": event.jobId,
    }
    if ignored:
        extra["outcome"] = Outcome.IGNORED.value
    logger.info(message, extra=extra)


class ResultsConsumer:
    """Long-poll processing-results and delete only handled messages."""

    def __init__(
        self,
        sqs: Any,
        queue_url: str,
        handler: ProcessingResultsHandler,
        *,
        wait_seconds: int = 20,
        max_messages: int = 10,
    ) -> None:
        self.sqs = sqs
        self.queue_url = queue_url
        self.handler = handler
        self.wait_seconds = wait_seconds
        self.max_messages = max_messages

    def run(self, stop: threading.Event) -> None:
        """Poll until ``stop`` is set. Errors are logged and retried after a pause."""
        while not stop.is_set():
            try:
                self.poll_once()
            except Exception:
                logger.exception(
                    "Processing results consumer failed",
                    extra={"event": "results.poll_failed"},
                )
                stop.wait(5)

    def poll_once(self) -> int:
        response = self.sqs.receive_message(
            QueueUrl=self.queue_url,
            MaxNumberOfMessages=self.max_messages,
            WaitTimeSeconds=self.wait_seconds,
            AttributeNames=["ApproximateReceiveCount"],
        )
        messages = response.get("Messages", [])
        for message in messages:
            self.process(message)
        return len(messages)

    def process(self, message: dict[str, Any]) -> bool:
        """Handle one message. True when it was deleted."""
        receives = message.get("Attributes", {}).get("ApproximateReceiveCount")
        context = {"messageId": message.get("MessageId"), "receiveCount": receives}
        try:
            outcome = self.handler.handle(message.get("Body", ""))
        except LeaveForDlq as err:
            logger.error(
                "processing result left for the DLQ: %s",
                err,
                extra={"event": "result.rejected", **context},
            )
            return False
        except Exception:
            # Transient (database, S3): redelivered after the visibility timeout.
            logger.exception(
                "processing result will be retried",
                extra={"event": "result.retry", **context},
            )
            return False
        self.sqs.delete_message(
            QueueUrl=self.queue_url, ReceiptHandle=message["ReceiptHandle"]
        )
        logger.info(
            "processing result handled",
            extra={"event": "result.handled", "outcome": outcome.value, **context},
        )
        return True
