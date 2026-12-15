"""Create a job, its source tasks and their request events atomically."""

import json
import logging
import os
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator, FormatChecker
from proofolio_contracts.models import (
    CreateJobResponse,
    CvExtractRequested,
    GithubAnalyzeRequested,
    LinkedinExtractRequested,
    SourceType,
    TaskStatus,
)
from proofolio_contracts.models import (
    JobTask as ResponseTask,
)
from pydantic import BaseModel
from referencing import Registry, Resource
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import CoreOutbox, Job, JobTask
from core_backend.ingestion import IngestedSources

logger = logging.getLogger(__name__)

EXTRACTION_REQUESTS: dict[str, tuple[str, str, type[BaseModel], str]] = {
    "CV": ("cv-extraction", "cv.extract.requested", CvExtractRequested, "cvS3Key"),
    "GITHUB": (
        "github-analysis",
        "github.analyze.requested",
        GithubAnalyzeRequested,
        "githubUsername",
    ),
    "LINKEDIN": (
        "linkedin-extraction",
        "linkedin.extract.requested",
        LinkedinExtractRequested,
        "linkedinS3Key",
    ),
}


def _schema_root() -> Path:
    configured = os.environ.get("CONTRACTS_SCHEMA_DIR")
    if configured:
        return Path(configured)
    candidates = [Path.cwd(), *Path.cwd().parents]
    return next(
        path / "contracts" / "schemas"
        for path in candidates
        if (path / "contracts" / "schemas").is_dir()
    )


@lru_cache(maxsize=16)
def _schema_validator(folder: str, name: str) -> Draft202012Validator:
    """Validator for contracts/schemas/{folder}/{name}.schema.json."""
    root = _schema_root()
    registry = Registry()
    # Every schema is registered, so references across folders resolve.
    for path in root.rglob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    schema = json.loads(
        (root / folder / f"{name}.schema.json").read_text(encoding="utf-8")
    )
    return Draft202012Validator(
        schema, registry=registry, format_checker=FormatChecker()
    )


def _event_validator(event_type: str) -> Draft202012Validator:
    return _schema_validator("events", event_type)


def create_job(
    sources: IngestedSources, factory: sessionmaker[Session]
) -> CreateJobResponse:
    requested = [("CV", sources.cv_s3_key)]
    if sources.github_username:
        requested.append(("GITHUB", sources.github_username))
    if sources.linkedin_s3_key:
        requested.append(("LINKEDIN", sources.linkedin_s3_key))

    response_tasks = []
    with factory.begin() as db:
        job = Job(
            id=sources.job_id,
            user_id=sources.user_id,
            template_id=sources.template_id,
            status="QUEUED",
        )
        db.add(job)
        for source_type, source in requested:
            task = JobTask(
                id=uuid4(),
                job_id=sources.job_id,
                source_type=source_type,
                status="PENDING",
                attempt=1,
            )
            db.add(task)
            enqueue_extraction(db, job, task, source)
            response_tasks.append(
                ResponseTask(
                    taskId=str(task.id),
                    sourceType=SourceType(source_type),
                    status=TaskStatus.PENDING,
                )
            )
    for created in response_tasks:
        logger.info(
            "job task created",
            extra={
                "event": "job.created",
                "jobId": str(sources.job_id),
                "taskId": created.taskId,
                "sourceType": created.sourceType.value,
            },
        )
    return CreateJobResponse(
        jobId=str(sources.job_id), status="QUEUED", tasks=response_tasks
    )


def enqueue_extraction(db: Session, job: Job, task: JobTask, source: str) -> None:
    queue, event_type, model, input_field = EXTRACTION_REQUESTS[task.source_type]
    event = model.model_validate(
        {
            "schemaVersion": 1,
            "eventId": uuid4(),
            "event": event_type,
            "occurredAt": datetime.now(UTC).replace(microsecond=0),
            "jobId": str(job.id),
            "taskId": str(task.id),
            "userId": str(job.user_id),
            "attempt": task.attempt,
            input_field: source,
        }
    )
    payload = event.model_dump(mode="json", exclude_none=True)
    _event_validator(event_type).validate(payload)
    db.add(CoreOutbox(queue=queue, event_type=event_type, payload=payload))
