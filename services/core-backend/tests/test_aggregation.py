"""Profile aggregation (BE-15): golden merges, schema, provenance and publishing."""

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from sqlalchemy import (
    CheckConstraint,
    Column,
    DefaultClause,
    Table,
    create_engine,
    event,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

from core_backend.aggregation import (
    AggregationError,
    ProfileAggregator,
    SourceResult,
    build_unified_profile,
)
from core_backend.db_models import (
    CoreOutbox,
    ExtractionResult,
    Job,
    JobTask,
    Profile,
)

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "contracts" / "examples"
SCHEMAS = ROOT / "contracts" / "schemas"
GOLDEN = Path(__file__).parent / "golden" / "aggregation"
TASK_IDS = {"CV": "task-cv", "GITHUB": "task-github", "LINKEDIN": "task-linkedin"}
EXAMPLE_FILES = {
    "CV": "cv-result.json",
    "GITHUB": "github-result.json",
    "LINKEDIN": "linkedin-result.json",
}


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type: JSONB, _compiler: object, **_kw: object) -> str:
    return "JSON"


def validator(path: str) -> Draft202012Validator:
    registry: Registry[Any] = Registry()
    for file in SCHEMAS.rglob("*.schema.json"):
        schema = json.loads(file.read_text(encoding="utf-8"))
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    schema = json.loads((SCHEMAS / path).read_text(encoding="utf-8"))
    return Draft202012Validator(schema, registry=registry)


def example(source: str, job_id: str = "job-456", task_id: str | None = None) -> Any:
    data = json.loads((EXAMPLES / EXAMPLE_FILES[source]).read_text(encoding="utf-8"))
    data["jobId"] = job_id
    data["taskId"] = task_id or TASK_IDS[source]
    return data


def resolve(document: Any, pointer: str) -> Any:
    """RFC 6901; raises if the pointer does not resolve."""
    node = document
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def assert_valid(document: dict[str, Any], sources: dict[str, Any]) -> None:
    validator("profile/unified-profile.schema.json").validate(document)
    for entry in document.get("provenance", []):
        resolve(document, entry["path"])  # into the stored document
        source = next(
            data
            for data in sources.values()
            if data["taskId"] == entry["taskId"]
            and data["sourceType"] == entry["sourceType"]
        )
        resolve(source, "/" + entry["reference"])  # into the source result
    # Ids that are table columns are not repeated in the stored JSON.
    stored = json.dumps(document)
    for key in ("jobId", "userId", "profileId", "job_id", "user_id", "profile_id"):
        assert f'"{key}"' not in stored


# -- golden merges -------------------------------------------------------------------

CASES = {
    "cv-only": ("CV",),
    "cv-github": ("CV", "GITHUB"),
    "cv-linkedin": ("CV", "LINKEDIN"),
    "all-sources": ("CV", "GITHUB", "LINKEDIN"),
    # A failed GitHub task has no result: aggregation sees the CV only.
    "cv-failed-github": ("CV",),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_golden_profiles(case: str) -> None:
    sources = {source: example(source) for source in CASES[case]}
    document = build_unified_profile(
        [SourceResult(s, TASK_IDS[s], data) for s, data in sources.items()]
    )

    assert_valid(document, sources)
    golden = GOLDEN / f"{case}.json"
    if os.environ.get("UPDATE_GOLDEN"):
        golden.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert document == json.loads(golden.read_text(encoding="utf-8"))


def test_merge_rules() -> None:
    document = build_unified_profile(
        [
            SourceResult(s, TASK_IDS[s], example(s))
            for s in ("GITHUB", "LINKEDIN", "CV")  # input order does not matter
        ]
    )
    profile = document["profile"]

    assert document["sourceTypes"] == ["CV", "GITHUB", "LINKEDIN"]
    # Scalars: CV first, then LinkedIn for what the CV lacks.
    assert profile["summary"] == example("CV")["profile"]["summary"]
    assert profile["headline"] == example("LINKEDIN")["profile"]["headline"]
    # The same internship in CV and LinkedIn is one entry, filled from the CV.
    assert len(profile["workExperience"]) == 1
    assert profile["workExperience"][0]["description"].startswith("Developed")
    assert len(profile["education"]) == 1
    # Skills: one per name; OBSERVED GitHub technologies count, INFERRED do not.
    assert [s.casefold() for s in profile["skills"]].count("java") == 1
    assert "Docker" in profile["skills"]
    assert "Maven" not in profile["skills"]
    repo = next(p for p in profile["projects"] if p["name"] == "portfolio-api")
    assert repo["technologies"] == ["Java", "Maven", "Docker"]
    maven = next(
        e
        for e in document["provenance"]
        if e["path"] == f"/profile/projects/{profile['projects'].index(repo)}"
        "/technologies/1"
    )
    inferred = resolve(example("GITHUB"), "/" + maven["reference"])
    assert inferred == {**inferred, "name": "Maven", "certainty": "INFERRED"}
    # An explicitly empty category stays known-empty.
    assert profile["certifications"] == []


def test_experience_is_kept_apart_when_dates_do_not_overlap() -> None:
    cv, linkedin = example("CV"), example("LINKEDIN")
    linkedin["profile"]["workExperience"] = [
        {
            "company": "EXAMPLE company.",
            "position": "software developer intern",
            "startDate": "2025-01",
            "endDate": "2025-03",
        },
        {"company": "Example Company", "position": "Software Developer Intern"},
    ]
    document = build_unified_profile(
        [SourceResult("CV", "task-cv", cv), SourceResult("LINKEDIN", "t-li", linkedin)]
    )
    jobs = document["profile"]["workExperience"]
    # The 2025 internship is a different job; the undated one matches the CV entry.
    assert [j.get("startDate") for j in jobs] == ["2026-07", "2025-01"]


def test_cv_is_required() -> None:
    with pytest.raises(AggregationError):
        build_unified_profile([SourceResult("GITHUB", "t", example("GITHUB"))])


# -- storing and publishing ---------------------------------------------------------


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine("sqlite://")

    @event.listens_for(engine, "connect")
    def attach(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("ATTACH DATABASE ':memory:' AS core")
        dbapi_connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)
        dbapi_connection.create_function(
            "jsonb_typeof",
            1,
            lambda value: "array" if isinstance(json.loads(value), list) else "object",
        )

    models = (Job, JobTask, ExtractionResult, Profile, CoreOutbox)
    tables = [cast(Table, m.__table__) for m in models]
    warnings = cast(Column[Any], Job.__table__.c.warnings)
    checks = [
        (table, constraint)
        for table in tables
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    ]
    original_default = warnings.server_default
    try:
        for table, constraint in checks:
            table.constraints.remove(constraint)
        warnings.server_default = DefaultClause(text("'[]'"))
        for table in tables:
            table.create(engine)
        yield sessionmaker(engine, expire_on_commit=False)
    finally:
        for table, constraint in checks:
            table.constraints.add(constraint)
        warnings.server_default = original_default
        engine.dispose()


class FakeStore:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def read(self, key: str) -> bytes:
        return self.objects[key]


USER_ID = uuid4()


def make_job(
    factory: sessionmaker[Session],
    store: FakeStore,
    completed: tuple[str, ...],
    failed: tuple[str, ...] = (),
    status: str = "AGGREGATING",
) -> UUID:
    job_id = uuid4()
    with factory.begin() as db:
        db.add(
            Job(
                id=job_id,
                user_id=USER_ID,
                template_id="classic",
                status=status,
                warnings=[
                    {
                        "sourceType": source,
                        "errorCode": "SOURCE_UNAVAILABLE",
                        "message": "We could not read this source.",
                    }
                    for source in failed
                ],
            )
        )
        for source in (*completed, *failed):
            task_id = uuid4()
            done = source in completed
            db.add(
                JobTask(
                    id=task_id,
                    job_id=job_id,
                    source_type=source,
                    status="COMPLETED" if done else "FAILED",
                    attempt=1,
                )
            )
            if done:
                key = f"{job_id}/{task_id}/{source.lower()}.json"
                data = example(source, str(job_id), str(task_id))
                store.objects[key] = json.dumps(data).encode()
                db.add(
                    ExtractionResult(
                        job_task_id=task_id,
                        source_type=source,
                        result_s3_key=key,
                        result_data=data,
                    )
                )
    return job_id


def outbox(factory: sessionmaker[Session]) -> list[CoreOutbox]:
    with factory() as db:
        return list(db.scalars(select(CoreOutbox)))


def test_aggregation_stores_profile_and_queues_profile_ready(
    factory: sessionmaker[Session],
) -> None:
    store = FakeStore()
    job_id = make_job(factory, store, ("CV", "LINKEDIN"), failed=("GITHUB",))

    ProfileAggregator(factory, store)(job_id)

    with factory() as db:
        job = db.get(Job, job_id)
        profile = db.scalar(select(Profile).where(Profile.job_id == job_id))
    assert job is not None and profile is not None
    assert job.status == "GENERATING"
    assert len(job.warnings) == 1  # warnings stay on the job, untouched
    assert profile.user_id == USER_ID
    document = profile.profile_data
    assert document["sourceTypes"] == ["CV", "LINKEDIN"]
    assert "warnings" not in json.dumps(document)
    validator("profile/unified-profile.schema.json").validate(document)

    [row] = outbox(factory)
    assert (row.queue, row.event_type) == ("website-generation", "profile.ready")
    validator("events/profile.ready.schema.json").validate(row.payload)
    assert row.payload["jobId"] == str(job_id)
    assert row.payload["userId"] == str(USER_ID)
    assert row.payload["profileId"] == str(profile.id)
    assert row.payload["templateId"] == "classic"


def test_running_twice_publishes_profile_ready_once(
    factory: sessionmaker[Session],
) -> None:
    store = FakeStore()
    job_id = make_job(factory, store, ("CV", "GITHUB", "LINKEDIN"))
    aggregate = ProfileAggregator(factory, store)

    aggregate(job_id)
    aggregate(job_id)

    with factory() as db:
        profiles = db.scalar(
            select(func.count()).select_from(Profile).where(Profile.job_id == job_id)
        )
    assert profiles == 1
    assert len(outbox(factory)) == 1


def test_losing_a_race_publishes_nothing(factory: sessionmaker[Session]) -> None:
    """A run that passed the first check before another run stored the profile:
    INSERT ... ON CONFLICT DO NOTHING changes no row, so it writes no outbox row
    and does not touch the job."""
    store = FakeStore()
    job_id = make_job(factory, store, ("CV",))
    ProfileAggregator(factory, store)(job_id)
    with factory.begin() as db:  # as if the winner had not moved the job yet
        job = db.get(Job, job_id)
        assert job is not None
        job.status = "AGGREGATING"

    class LateRun(ProfileAggregator):
        def _already_stored(self, db: Session, job_id: UUID) -> bool:
            return False  # it looked before the winner committed

    LateRun(factory, store)(job_id)

    assert len(outbox(factory)) == 1
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Profile)) == 1
        job = db.get(Job, job_id)
        assert job is not None and job.status == "AGGREGATING"


@pytest.mark.parametrize("status", ["PROCESSING", "GENERATING", "FAILED"])
def test_job_not_aggregating_is_left_alone(
    factory: sessionmaker[Session], status: str
) -> None:
    store = FakeStore()
    job_id = make_job(factory, store, ("CV",), status=status)

    ProfileAggregator(factory, store)(job_id)

    assert outbox(factory) == []
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Profile)) == 0
        job = db.get(Job, job_id)
        assert job is not None and job.status == status


def test_invalid_result_stops_aggregation(factory: sessionmaker[Session]) -> None:
    store = FakeStore()
    job_id = make_job(factory, store, ("CV",))
    key = next(iter(store.objects))
    store.objects[key] = b'{"schemaVersion": 1}'

    with pytest.raises(AggregationError):
        ProfileAggregator(factory, store)(job_id)

    assert outbox(factory) == []
    with factory() as db:
        job = db.get(Job, job_id)
        assert job is not None and job.status == "AGGREGATING"
