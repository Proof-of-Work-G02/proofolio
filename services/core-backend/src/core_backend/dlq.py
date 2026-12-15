"""DLQ listener: fail the work behind every dead-lettered message.

SQS Event Contracts §2.1.1; Failure Handling Design §4.3; Core Backend §7a.

One listener reads all six dead-letter queues. A message is never deleted, never
changed and never processed as the event it carries: only its identifiers are read,
checked against the database, and used to mark the affected task or job failed with
RETRIES_EXHAUSTED. ``dlq_seen`` records it in the same transaction, so later
receives of the same message do nothing.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from proofolio_contracts.models import ErrorCode, FailureStage
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import DlqSeen, Job, JobTask, Profile
from core_backend.failures import (
    SOURCE_STAGES,
    Aggregate,
    Failure,
    fail_job,
    fail_publishing,
    fail_task,
    run_aggregation,
    start_aggregation_if_ready,
)
from core_backend.logging import log_context, message_ids
from core_backend.metrics import DLQ_MESSAGES

logger = logging.getLogger(__name__)

# Request queues whose messages carry a taskId.
SOURCE_DLQS = {
    "cv-extraction-dlq": "CV",
    "github-analysis-dlq": "GITHUB",
    "linkedin-extraction-dlq": "LINKEDIN",
}
RECEIVE_VISIBILITY_SECONDS = 30
# Upper bound on receives per queue and sweep; the rest is read on the next sweep.
MAX_BATCHES = 50


class DlqOutcome(StrEnum):
    APPLIED = "applied"  # something was marked failed
    IGNORED = "ignored"  # valid ids, but the work already moved on
    POISON = "poison"  # no usable ids: alarm only
    SEEN = "seen"  # handled on an earlier receive


class DlqListener:
    def __init__(
        self,
        sqs: Any,
        queues: Mapping[str, str],
        factory: sessionmaker[Session],
        aggregate: Aggregate,
    ) -> None:
        """``queues`` maps each DLQ name to its URL."""
        self.sqs = sqs
        self.queues = dict(queues)
        self.factory = factory
        self.aggregate = aggregate

    def run(self, stop: threading.Event, interval: float) -> None:
        while not stop.is_set():
            self.sweep(stop)
            stop.wait(interval)

    def sweep(self, stop: threading.Event | None = None) -> None:
        """Read every DLQ once. One unreachable queue does not block the others."""
        for name, url in self.queues.items():
            if stop is not None and stop.is_set():
                return
            try:
                self._drain(name, url)
            except Exception:
                logger.exception(
                    "DLQ could not be read",
                    extra={"event": "dlq.poll_failed", "queue": name},
                )

    def _drain(self, name: str, url: str) -> None:
        for _ in range(MAX_BATCHES):
            messages = self.sqs.receive_message(
                QueueUrl=url,
                MaxNumberOfMessages=10,
                WaitTimeSeconds=1,
                # Hidden only briefly, so operators can still inspect and redrive.
                VisibilityTimeout=RECEIVE_VISIBILITY_SECONDS,
            ).get("Messages", [])
            if not messages:
                return
            for message in messages:
                body = message.get("Body", "")
                try:
                    with log_context(**message_ids(body)):
                        self.handle(name, message["MessageId"], body)
                except Exception:
                    # Nothing was recorded, so a later receive tries again.
                    logger.exception(
                        "DLQ message will be retried",
                        extra={
                            "event": "dlq.retry",
                            "queue": name,
                            "messageId": message.get("MessageId"),
                        },
                    )

    def handle(self, dlq_name: str, message_id: str, body: str) -> DlqOutcome:
        data = _parse(body)
        aggregate_job: UUID | None = None
        with self.factory.begin() as db:
            if not _record(db, dlq_name, message_id):
                return DlqOutcome.SEEN
            outcome, job_id = _mark_failed(db, dlq_name, data)
            if outcome is DlqOutcome.APPLIED and job_id is not None:
                if start_aggregation_if_ready(db, job_id):
                    aggregate_job = job_id
        _alarm(dlq_name, message_id, data, outcome)
        DLQ_MESSAGES.labels(dlq_name, outcome.value).inc()
        if aggregate_job is not None:
            run_aggregation(self.aggregate, aggregate_job)
        return outcome


def _parse(body: str) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except (ValueError, TypeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _record(db: Session, dlq_name: str, message_id: str) -> bool:
    """INSERT ... ON CONFLICT DO NOTHING; False if the message was already handled."""
    insert = (
        postgresql.insert
        if db.get_bind().dialect.name == "postgresql"
        else sqlite.insert
    )
    statement = (
        insert(DlqSeen)
        .values(dlq_name=dlq_name, message_id=message_id)
        .on_conflict_do_nothing(index_elements=["dlq_name", "message_id"])
        .returning(DlqSeen.message_id)
    )
    return db.scalar(statement) is not None


def _mark_failed(
    db: Session, dlq_name: str, data: dict[str, Any]
) -> tuple[DlqOutcome, UUID | None]:
    """Fail what the message was about. The ids are untrusted: they must match the
    database and each other, or the message counts as poison."""
    poison = (DlqOutcome.POISON, None)
    job_id = _uuid(data.get("jobId"))
    if job_id is None:
        return poison
    job = db.get(Job, job_id, with_for_update=True)
    if job is None:
        return poison
    if "userId" in data and data["userId"] != str(job.user_id):
        return poison

    now = datetime.now(UTC)
    source = SOURCE_DLQS.get(dlq_name)
    if source is not None or (
        dlq_name == "processing-results-dlq" and "taskId" in data
    ):
        task_id = _uuid(data.get("taskId"))
        task = db.get(JobTask, task_id) if task_id else None
        if task is None or task.job_id != job.id:
            return poison
        if (source or data.get("sourceType", task.source_type)) != task.source_type:
            return poison
        failure = Failure.of(
            ErrorCode.RETRIES_EXHAUSTED, SOURCE_STAGES[task.source_type]
        )
        attempt = data.get("attempt", 1)
        changed = job.status != "FAILED" and fail_task(
            db, job, task, attempt if isinstance(attempt, int) else 0, failure, now
        )
        return (DlqOutcome.APPLIED if changed else DlqOutcome.IGNORED), job_id

    stage = _website_stage(dlq_name, data)
    if stage is FailureStage.WEBSITE_GENERATION:
        profile_id = _uuid(data.get("profileId"))
        if profile_id is None or not db.scalar(
            select(Profile.id).where(Profile.id == profile_id, Profile.job_id == job_id)
        ):
            return poison
        failure = Failure.of(ErrorCode.RETRIES_EXHAUSTED, stage)
        changed = fail_job(db, job_id, "GENERATING", failure, now)
    elif stage is FailureStage.WEBSITE_PUBLISHING:
        website_id = _uuid(data.get("websiteId"))
        if website_id is None or website_id != job.website_id:
            return poison
        failure = Failure.of(ErrorCode.RETRIES_EXHAUSTED, stage)
        changed = fail_publishing(db, job_id, failure, now)
    else:
        return poison
    return (DlqOutcome.APPLIED if changed else DlqOutcome.IGNORED), job_id


def _website_stage(dlq_name: str, data: dict[str, Any]) -> FailureStage | None:
    """Which website step the dead-lettered message belonged to."""
    if dlq_name == "website-generation-dlq":
        return FailureStage.WEBSITE_GENERATION
    if dlq_name == "website-publishing-dlq":
        return FailureStage.WEBSITE_PUBLISHING
    event = data.get("event")
    if event == "website.generated":
        return FailureStage.WEBSITE_GENERATION
    if event == "website.published":
        return FailureStage.WEBSITE_PUBLISHING
    if event == "website.failed":
        stage = data.get("stage")
        if stage in (
            FailureStage.WEBSITE_GENERATION.value,
            FailureStage.WEBSITE_PUBLISHING.value,
        ):
            return FailureStage(stage)
    return None


def _alarm(
    dlq_name: str, message_id: str, data: dict[str, Any], outcome: DlqOutcome
) -> None:
    """Every dead letter is an alarm (§9). Only ids are logged, never the body."""
    ids = {
        key: str(parsed)
        for key in ("jobId", "taskId", "eventId")
        if (parsed := _uuid(data.get(key))) is not None
    }
    logger.error(
        "dead-lettered message",
        extra={
            "event": "dlq.poison" if outcome is DlqOutcome.POISON else "dlq.message",
            "queue": dlq_name,
            "messageId": message_id,
            "outcome": outcome.value,
            **ids,
        },
    )
