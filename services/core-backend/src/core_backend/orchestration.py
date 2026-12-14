"""Create a job, its source tasks and their request events atomically."""

import json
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
    requested: list[tuple[str, str, str, type[BaseModel], dict[str, str]]] = [
        (
            "CV",
            "cv-extraction",
            "cv.extract.requested",
            CvExtractRequested,
            {"cvS3Key": sources.cv_s3_key},
        ),
    ]
    if sources.github_username:
        requested.append(
            (
                "GITHUB",
                "github-analysis",
                "github.analyze.requested",
                GithubAnalyzeRequested,
                {"githubUsername": sources.github_username},
            )
        )
    if sources.linkedin_s3_key:
        requested.append(
            (
                "LINKEDIN",
                "linkedin-extraction",
                "linkedin.extract.requested",
                LinkedinExtractRequested,
                {"linkedinS3Key": sources.linkedin_s3_key},
            )
        )

    response_tasks = []
    with factory.begin() as db:
        db.add(
            Job(
                id=sources.job_id,
                user_id=sources.user_id,
                template_id=sources.template_id,
                status="QUEUED",
            )
        )
        for source_type, queue, event_type, model, input_fields in requested:
            task_id = uuid4()
            db.add(
                JobTask(
                    id=task_id,
                    job_id=sources.job_id,
                    source_type=source_type,
                    status="PENDING",
                    attempt=1,
                )
            )
            # Generated contract models reject unknown or invalid fields.
            event = model.model_validate(
                {
                    "schemaVersion": 1,
                    "eventId": uuid4(),
                    "event": event_type,
                    "occurredAt": datetime.now(UTC).replace(microsecond=0),
                    "jobId": str(sources.job_id),
                    "taskId": str(task_id),
                    "userId": str(sources.user_id),
                    "attempt": 1,
                    **input_fields,
                }
            )
            payload = event.model_dump(mode="json", exclude_none=True)
            _event_validator(event_type).validate(payload)
            db.add(
                CoreOutbox(
                    queue=queue,
                    event_type=event_type,
                    payload=payload,
                )
            )
            response_tasks.append(
                ResponseTask(
                    taskId=str(task_id),
                    sourceType=SourceType(source_type),
                    status=TaskStatus.PENDING,
                )
            )
    return CreateJobResponse(
        jobId=str(sources.job_id), status="QUEUED", tasks=response_tasks
    )
