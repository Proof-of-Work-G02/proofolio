"""Profile aggregation: build the unified profile and publish profile.ready (BE-15).

Shared Data Contracts §4 and §8, Core Backend §2.4 and §7a, Failure Handling Design
§6.4 and §7.

The results consumer calls ``ProfileAggregator`` after it moved the job to
AGGREGATING. The extraction results are read from S3 (the source of truth), merged
by the pure function ``build_unified_profile`` and validated against
``unified-profile.schema.json``. One transaction then inserts the profile
(``UNIQUE(job_id)``, ``ON CONFLICT DO NOTHING``), moves the job
AGGREGATING -> GENERATING and writes the ``profile.ready`` outbox row, so a repeat
run changes nothing and publishes nothing.

Merge rules (team proposal, refined in review):

- Scalar fields come from the first source that has them: CV, then LinkedIn.
  GitHub results have no profile-level fields.
- List entries are appended in source order (CV, LinkedIn, GitHub) and never
  reordered, so provenance paths stay valid. An entry that matches an existing one
  (for work experience: normalized company and position, overlapping dates) is
  merged into it: fields it lacks are filled, existing values are never replaced.
- GitHub repositories become projects. All their technologies are listed on the
  project; only OBSERVED technologies are added to skills. INFERRED ones are never
  promoted: their provenance points to the source entry that carries the certainty.
- Every value carries provenance: a JSON Pointer into the stored document plus a
  pointer into the source result. Nothing is invented or derived.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from jsonschema import ValidationError as SchemaValidationError
from proofolio_contracts.models import ProfileReady
from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session, sessionmaker

from core_backend.db_models import CoreOutbox, ExtractionResult, Job, JobTask, Profile
from core_backend.orchestration import _event_validator, _schema_validator
from core_backend.results import RESULT_SCHEMAS, ResultStore

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
PROFILE_READY_QUEUE = "website-generation"
SOURCE_TYPES_ORDER = ("CV", "GITHUB", "LINKEDIN")
SCALAR_FIELDS = ("fullName", "headline", "location", "email", "phone", "summary")
# Shared Data Contracts §4.1; keys are written in this order (pointers do not change).
PROFILE_FIELDS = (
    *SCALAR_FIELDS[:5],
    "links",
    "summary",
    "workExperience",
    "education",
    "skills",
    "projects",
    "certifications",
    "languages",
    "volunteering",
    "awards",
)

Item = dict[str, Any]
Match = Callable[[Item, Item], bool]


class AggregationError(Exception):
    """The results cannot be aggregated; the job stays AGGREGATING and the watchdog
    fails it with TIMEOUT (Failure Handling Design §6.4)."""


@dataclass(frozen=True)
class SourceResult:
    source_type: str  # CV, GITHUB or LINKEDIN
    task_id: str
    data: dict[str, Any]  # the validated extraction result


# -- matching ------------------------------------------------------------------------


def _norm(value: Any) -> str:
    """Case, punctuation and spacing do not make two values different."""
    return " ".join(re.sub(r"[^\w\s]", " ", str(value).casefold()).split())


def _norm_url(value: str) -> str:
    return value.strip().casefold().rstrip("/")


def _same(a: Item, b: Item, key: str) -> bool:
    """Both have the value and it is the same."""
    return key in a and key in b and _norm(a[key]) == _norm(b[key])


def _compatible(a: Item, b: Item, key: str) -> bool:
    """The value does not contradict: missing on one side or the same."""
    return key not in a or key not in b or _norm(a[key]) == _norm(b[key])


def _date_bound(value: str, *, end: bool) -> date:
    """First (or last) day a partial date (YYYY, YYYY-MM, YYYY-MM-DD) can mean."""
    parts = [int(part) for part in value.split("-")]
    year = parts[0]
    month = parts[1] if len(parts) > 1 else (12 if end else 1)
    if len(parts) > 2:
        day = parts[2]
    else:
        day = calendar.monthrange(year, month)[1] if end else 1
    return date(year, month, day)


def _dates_overlap(a: Item, b: Item) -> bool:
    """Unknown dates never rule a match out; a missing end is open-ended."""

    def span(item: Item) -> tuple[date, date]:
        start = item.get("startDate")
        end = item.get("endDate")
        return (
            _date_bound(start, end=False) if start else date.min,
            _date_bound(end, end=True) if end else date.max,
        )

    a_start, a_end = span(a)
    b_start, b_end = span(b)
    return a_start <= b_end and b_start <= a_end


def _same_job(a: Item, b: Item) -> bool:
    return _same(a, b, "company") and _same(a, b, "position") and _dates_overlap(a, b)


def _same_education(a: Item, b: Item) -> bool:
    return (
        _same(a, b, "institution")
        and _compatible(a, b, "degree")
        and _compatible(a, b, "fieldOfStudy")
        and _dates_overlap(a, b)
    )


def _same_project(a: Item, b: Item) -> bool:
    if "url" in a and "url" in b:
        return _norm_url(a["url"]) == _norm_url(b["url"])
    return _same(a, b, "name")


def _same_named(a: Item, b: Item) -> bool:
    """Certifications and awards."""
    return _same(a, b, "name") and _compatible(a, b, "issuer")


def _same_language(a: Item, b: Item) -> bool:
    return _same(a, b, "name")


def _same_volunteering(a: Item, b: Item) -> bool:
    return (
        _same(a, b, "organization")
        and _compatible(a, b, "role")
        and _dates_overlap(a, b)
    )


LIST_MATCHERS: dict[str, Match] = {
    "workExperience": _same_job,
    "education": _same_education,
    "projects": _same_project,
    "certifications": _same_named,
    "languages": _same_language,
    "volunteering": _same_volunteering,
    "awards": _same_named,
}


# -- building ------------------------------------------------------------------------


def _pointer(*tokens: str | int) -> str:
    """JSON Pointer (RFC 6901) into the stored document."""
    escaped = (str(t).replace("~", "~0").replace("/", "~1") for t in tokens)
    return "/" + "/".join(escaped)


@dataclass
class _Builder:
    profile: dict[str, Any] = field(default_factory=dict)
    provenance: list[dict[str, str]] = field(default_factory=list)

    def note(self, source: SourceResult, reference: str, *path: str | int) -> None:
        self.provenance.append(
            {
                "path": _pointer("profile", *path),
                "sourceType": source.source_type,
                "taskId": source.task_id,
                "reference": reference,
            }
        )

    def scalars(self, source: SourceResult) -> None:
        values = source.data.get("profile", {})
        for name in SCALAR_FIELDS:
            if name in values and name not in self.profile:
                self.profile[name] = values[name]
                self.note(source, f"profile/{name}", name)

    def strings(
        self,
        name: str,
        values: Iterable[tuple[str, str]],
        source: SourceResult,
        key: Callable[[str], str] = _norm,
    ) -> None:
        """Append (value, reference) pairs to a list of strings without duplicates."""
        target: list[str] = self.profile.setdefault(name, [])
        seen = {key(existing): i for i, existing in enumerate(target)}
        for value, reference in values:
            index = seen.get(key(value))
            if index is None:
                index = seen[key(value)] = len(target)
                target.append(value)
            self.note(source, reference, name, index)

    def items(self, name: str, source: SourceResult) -> None:
        """Append or merge the entries of one object list from a canonical profile."""
        values = source.data.get("profile", {})
        if name not in values:
            return
        self.profile.setdefault(name, [])
        for i, item in enumerate(values[name]):
            self.item(name, dict(item), source, f"profile/{name}/{i}", item_fields=None)

    def item(
        self,
        name: str,
        item: Item,
        source: SourceResult,
        reference: str,
        item_fields: dict[str, str] | None,
    ) -> int:
        """Append ``item`` or fill the gaps of the entry it matches; returns its index.

        ``item_fields`` maps a field to its source reference when it is not simply
        ``{reference}/{field}`` (GitHub repositories)."""
        target: list[Item] = self.profile.setdefault(name, [])
        match = LIST_MATCHERS[name]
        index = next((i for i, e in enumerate(target) if match(e, item)), None)
        if index is None:
            target.append(item)
            index = len(target) - 1
            self.note(source, reference, name, index)
            return index
        existing = target[index]
        self.note(source, reference, name, index)
        for key, value in item.items():
            if key in existing:
                continue
            existing[key] = value
            field_ref = (item_fields or {}).get(key, f"{reference}/{key}")
            self.note(source, field_ref, name, index, key)
        return index

    def profile_source(self, source: SourceResult) -> None:
        """CV or LinkedIn: both use the canonical professional profile."""
        values = source.data.get("profile", {})
        self.scalars(source)
        if "links" in values:
            self.strings(
                "links",
                ((url, f"profile/links/{i}") for i, url in enumerate(values["links"])),
                source,
                key=_norm_url,
            )
        if "skills" in values:
            self.strings(
                "skills",
                ((s, f"profile/skills/{i}") for i, s in enumerate(values["skills"])),
                source,
            )
        for name in LIST_MATCHERS:
            if name == "projects":
                self.project_items(source)
            else:
                self.items(name, source)

    def project_items(self, source: SourceResult) -> None:
        values = source.data.get("profile", {})
        if "projects" not in values:
            return
        self.profile.setdefault("projects", [])
        for i, project in enumerate(values["projects"]):
            reference = f"profile/projects/{i}"
            technologies = project.get("technologies")
            entry = {k: v for k, v in project.items() if k != "technologies"}
            if technologies is not None:
                entry["technologies"] = []
            index = self.item("projects", entry, source, reference, item_fields=None)
            if technologies is not None:
                self.technologies(
                    index,
                    [
                        (t, f"{reference}/technologies/{j}")
                        for j, t in enumerate(technologies)
                    ],
                    source,
                )

    def technologies(
        self, index: int, values: Sequence[tuple[str, str]], source: SourceResult
    ) -> None:
        project = self.profile["projects"][index]
        target: list[str] = project.setdefault("technologies", [])
        seen = {_norm(t) for t in target}
        for name, reference in values:
            if _norm(name) in seen:
                continue
            seen.add(_norm(name))
            target.append(name)
            self.note(
                source, reference, "projects", index, "technologies", len(target) - 1
            )

    def github(self, source: SourceResult) -> None:
        for r, repo in enumerate(source.data["repositories"]):
            reference = f"repositories/{r}"
            entry: Item = {"name": repo["name"], "url": repo["url"]}
            fields: dict[str, str] = {}
            if "description" in repo:
                entry["description"] = repo["description"]
            elif "projectSummary" in repo:
                entry["description"] = repo["projectSummary"]
                fields["description"] = f"{reference}/projectSummary"
            technologies = repo.get("technologies", [])
            if technologies:
                entry["technologies"] = []
            index = self.item("projects", entry, source, reference, item_fields=fields)
            self.technologies(
                index,
                [
                    (t["name"], f"{reference}/technologies/{j}")
                    for j, t in enumerate(technologies)
                ],
                source,
            )
            observed = [
                (t["name"], f"{reference}/technologies/{j}")
                for j, t in enumerate(technologies)
                if t["certainty"] == "OBSERVED"
            ]
            if observed:
                self.strings("skills", observed, source)


def build_unified_profile(sources: Sequence[SourceResult]) -> dict[str, Any]:
    """Merge the completed extraction results into a ``UnifiedProfile`` document."""
    by_type = {source.source_type: source for source in sources}
    if "CV" not in by_type:
        raise AggregationError("the CV result is required")
    builder = _Builder()
    for source_type in ("CV", "LINKEDIN"):
        if source_type in by_type:
            builder.profile_source(by_type[source_type])
    if "GITHUB" in by_type:
        builder.github(by_type["GITHUB"])
    # A project entry that gained no technologies keeps none.
    for project in builder.profile.get("projects", []):
        if project.get("technologies") == []:
            del project["technologies"]
    document: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "sourceTypes": [s for s in SOURCE_TYPES_ORDER if s in by_type],
        "profile": {
            k: builder.profile[k] for k in PROFILE_FIELDS if k in builder.profile
        },
    }
    if builder.provenance:
        document["provenance"] = builder.provenance
    return document


# -- storing and publishing ---------------------------------------------------------


class ProfileAggregator:
    """``aggregate(job_id)`` for the results consumer (BE-14)."""

    def __init__(self, factory: sessionmaker[Session], store: ResultStore) -> None:
        self.factory = factory
        self.store = store

    def __call__(self, job_id: UUID) -> None:
        with self.factory() as db:
            job = db.get(Job, job_id)
            if job is None or job.status != "AGGREGATING":
                _log("aggregation skipped: job is not AGGREGATING", job_id)
                return
            if self._already_stored(db, job_id):
                _log("aggregation skipped: profile already stored", job_id)
                return
            rows = db.execute(
                select(JobTask.id, JobTask.source_type, ExtractionResult.result_s3_key)
                .join(ExtractionResult, ExtractionResult.job_task_id == JobTask.id)
                .where(JobTask.job_id == job_id, JobTask.status == "COMPLETED")
            ).all()

        sources = [
            self._read(job_id, task_id, source_type, key)
            for task_id, source_type, key in rows
        ]
        document = build_unified_profile(sources)
        try:
            _schema_validator("profile", "unified-profile").validate(document)
        except SchemaValidationError as err:
            raise AggregationError("the unified profile fails its schema") from err

        with self.factory.begin() as db:
            job = db.get(Job, job_id, with_for_update=True)
            if job is None or job.status != "AGGREGATING":
                _log("aggregation skipped: job is not AGGREGATING", job_id)
                return
            profile_id = uuid4()
            created_at = _insert_profile(db, profile_id, job, document)
            if created_at is None:
                _log("aggregation skipped: profile already stored", job_id)
                return
            # Website retry reservations compare occurredAt against PostgreSQL time.
            # SQLite returns its UTC timestamp without a time zone.
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=UTC)
            enqueue_profile_ready(
                db, job, profile_id, created_at.astimezone(UTC).replace(microsecond=0)
            )
            now = datetime.now(UTC)
            # The row is locked and was AGGREGATING, so this changes one row.
            db.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == "AGGREGATING")
                .values(status="GENERATING", status_changed_at=now, updated_at=now)
            )
        logger.info(
            "profile stored, profile.ready queued",
            extra={
                "event": "profile.ready",
                "jobId": str(job_id),
                "profileId": str(profile_id),
                "sourceTypes": document["sourceTypes"],
            },
        )

    def _already_stored(self, db: Session, job_id: UUID) -> bool:
        """Cheap check so a repeat run reads nothing from S3."""
        found = db.scalar(select(Profile.id).where(Profile.job_id == job_id))
        return found is not None

    def _read(
        self, job_id: UUID, task_id: UUID, source_type: str, key: str
    ) -> SourceResult:
        # S3 errors propagate: aggregation stops and the job stays AGGREGATING.
        try:
            data = json.loads(self.store.read(key))
            _schema_validator("extraction", RESULT_SCHEMAS[source_type]).validate(data)
        except (ValueError, SchemaValidationError) as err:
            raise AggregationError(f"{source_type} result is invalid") from err
        if data.get("jobId") != str(job_id) or data.get("taskId") != str(task_id):
            raise AggregationError(f"{source_type} result belongs to another task")
        return SourceResult(source_type, str(task_id), data)


def enqueue_profile_ready(
    db: Session,
    job: Job,
    profile_id: UUID,
    now: datetime,
    *,
    queue: str = PROFILE_READY_QUEUE,
) -> None:
    event = ProfileReady.model_validate(
        {
            "schemaVersion": 1,
            "eventId": uuid4(),
            "event": "profile.ready",
            "occurredAt": now,
            "jobId": str(job.id),
            "userId": str(job.user_id),
            "profileId": str(profile_id),
            "templateId": job.template_id,
        }
    )
    payload = event.model_dump(mode="json", exclude_none=True)
    _event_validator("profile.ready").validate(payload)
    db.add(CoreOutbox(queue=queue, event_type="profile.ready", payload=payload))


def _insert_profile(
    db: Session, profile_id: UUID, job: Job, document: dict[str, Any]
) -> datetime | None:
    """Return the database creation time, or None if the profile already exists.

    RETURNING tells whether a row was inserted: through a Session, rowcount is -1
    on PostgreSQL (psycopg)."""
    insert = (
        postgresql.insert
        if db.get_bind().dialect.name == "postgresql"
        else sqlite.insert
    )
    statement = (
        insert(Profile)
        .values(
            id=profile_id, user_id=job.user_id, job_id=job.id, profile_data=document
        )
        .on_conflict_do_nothing(index_elements=["job_id"])
        .returning(Profile.created_at)
    )
    return db.scalar(statement)


def _log(message: str, job_id: UUID) -> None:
    logger.info(message, extra={"event": "profile.aggregation", "jobId": str(job_id)})
