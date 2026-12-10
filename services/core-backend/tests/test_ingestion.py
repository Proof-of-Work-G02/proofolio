import io
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4
from zipfile import ZipFile

import boto3
import httpx
import pytest
from botocore.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from proofolio_contracts.models import (
    CreateJobResponse,
    ErrorResponse,
    JobTask,
    SourceType,
    TaskStatus,
)
from test_auth import auth_app as auth_app

from core_backend.auth import session_hash
from core_backend.db_models import SessionRecord, User
from core_backend.ingestion import IngestedSources, normalize_github
from core_backend.upload_storage import S3UploadStorage

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"


def fixture_document(group: str, suffix: str) -> bytes:
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    path = next(
        case["input"] for case in manifest[group] if case["input"].endswith(suffix)
    )
    return (FIXTURES / str(path)).read_bytes()


PDF = fixture_document("cv", ".pdf")
DOCX = fixture_document("cv", ".docx")
LINKEDIN = fixture_document("linkedin", ".pdf")
FilePart = tuple[str, tuple[str | None, bytes | str, str]]


def broken_docx_xml() -> bytes:
    output = io.BytesIO()
    with ZipFile(io.BytesIO(DOCX)) as source, ZipFile(output, "w") as target:
        for name in source.namelist():
            content = b"<broken" if name == "word/document.xml" else source.read(name)
            target.writestr(name, content)
    return output.getvalue()


class MemoryStorage:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.writes = 0

    def put(self, key: str, file: BinaryIO, content_type: str) -> None:
        self.writes += 1
        self.objects[key] = (file.read(), content_type)

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)

    def keys(self) -> list[str]:
        return list(self.objects)

    def read(self, key: str) -> bytes:
        return self.objects[key][0]


class RustFSStorage(S3UploadStorage):
    def keys(self) -> list[str]:
        result = self.client.list_objects_v2(Bucket=self.bucket)
        return [item["Key"] for item in result.get("Contents", []) if "Key" in item]

    def read(self, key: str) -> bytes:
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        try:
            return body.read()
        finally:
            body.close()


@pytest.fixture(
    params=["memory", pytest.param("rustfs", marks=pytest.mark.integration)]
)
def storage(
    request: pytest.FixtureRequest, auth_app: FastAPI
) -> Iterator[MemoryStorage | RustFSStorage]:
    if request.param == "memory":
        memory = MemoryStorage()
        auth_app.state.upload_storage = memory
        yield memory
        return
    settings = auth_app.state.settings
    client = boto3.client(
        "s3",
        endpoint_url=str(settings.aws_endpoint_url_s3),
        region_name=settings.aws_region,
        aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key.get_secret_value(),
        config=Config(
            connect_timeout=2,
            read_timeout=3,
            retries={"total_max_attempts": 1},
            s3={"addressing_style": "path"},
        ),
    )
    # Each test owns a disposable private bucket. Never erase shared development data.
    bucket = f"proofolio-ingestion-test-{uuid4().hex}"
    client.create_bucket(Bucket=bucket)
    real = RustFSStorage(client, bucket)
    auth_app.state.upload_storage = real
    try:
        yield real
    finally:
        for key in real.keys():
            real.delete(key)
        client.delete_bucket(Bucket=bucket)
        client.close()


@pytest.fixture
def submissions(auth_app: FastAPI) -> list[IngestedSources]:
    calls: list[IngestedSources] = []

    def create(sources: IngestedSources) -> CreateJobResponse:
        calls.append(sources)
        source_types = [SourceType.CV]
        if sources.github_username:
            source_types.append(SourceType.GITHUB)
        if sources.linkedin_s3_key:
            source_types.append(SourceType.LINKEDIN)
        return CreateJobResponse(
            jobId=str(sources.job_id),
            status="QUEUED",
            tasks=[
                JobTask(
                    taskId=str(uuid4()), sourceType=source, status=TaskStatus.PENDING
                )
                for source in source_types
            ],
        )

    auth_app.state.job_creator = create
    return calls


@pytest.fixture
def upload_client(
    auth_app: FastAPI, submissions: list[IngestedSources]
) -> Iterator[TestClient]:
    now = datetime.now(UTC)
    with auth_app.state.session_factory() as db:
        user = User(id=uuid4(), email="upload@example.com", name="Upload Example")
        db.add(user)
        db.flush()
        db.add(
            SessionRecord(
                id=session_hash("upload-session"),
                user_id=user.id,
                csrf_token="upload-csrf",
                created_at=now,
                last_seen_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
        db.commit()
    with TestClient(auth_app, base_url="https://localhost") as client:
        client.cookies.set("pf_session", "upload-session")
        client.headers["X-CSRF-Token"] = "upload-csrf"
        yield client


def parts() -> list[FilePart]:
    return [
        ("cv", ("resume.pdf", PDF, "application/pdf")),
        ("templateId", (None, "classic", "text/plain")),
    ]


@pytest.mark.parametrize("extension,content", [("pdf", PDF), ("docx", DOCX)])
@pytest.mark.parametrize("optional", [False, True])
@pytest.mark.parametrize("template", ["classic", "minimal"])
def test_valid_upload(
    upload_client: TestClient,
    auth_app: FastAPI,
    storage: MemoryStorage | RustFSStorage,
    submissions: list[IngestedSources],
    extension: str,
    content: bytes,
    optional: bool,
    template: str,
) -> None:
    files: list[FilePart] = [
        ("cv", (f"../../resume.{extension}", content, "application/octet-stream")),
        ("templateId", (None, template, "text/plain")),
    ]
    if optional:
        files += [
            (
                "githubUsername",
                (None, "https://github.com/alex-example/", "text/plain"),
            ),
            ("linkedinPdf", ("profile.pdf", LINKEDIN, "application/pdf")),
        ]
    response = upload_client.post("/api/jobs", files=files)
    assert response.status_code == 202, response.text
    result = CreateJobResponse.model_validate(response.json())
    assert UUID(result.jobId).version == 4
    assert len(result.tasks) == (3 if optional else 1)
    source = submissions[0]
    assert source.template_id == template
    assert source.github_username == ("alex-example" if optional else None)
    assert source.cv_s3_key == f"{source.user_id}/{result.jobId}/cv.{extension}"
    assert storage.read(source.cv_s3_key) == content
    assert len(storage.keys()) == (2 if optional else 1)
    if optional:
        assert (
            source.linkedin_s3_key
            == f"{source.user_id}/{result.jobId}/linkedin-profile.pdf"
        )
        assert storage.read(source.linkedin_s3_key) == LINKEDIN
    if isinstance(storage, RustFSStorage):
        for key in storage.keys():
            endpoint = str(auth_app.state.settings.aws_endpoint_url_s3)
            anonymous = httpx.get(f"{endpoint.rstrip('/')}/{storage.bucket}/{key}")
            assert anonymous.status_code == 403


INVALID_CASES = [
    ("missing_cv", 422, "VALIDATION_ERROR", "cv"),
    ("missing_template", 422, "VALIDATION_ERROR", "templateId"),
    ("bad_template", 422, "VALIDATION_ERROR", "templateId"),
    ("unknown_template", 400, "BAD_REQUEST", None),
    ("bad_github", 422, "VALIDATION_ERROR", "githubUsername"),
    ("linkedin_text", 422, "VALIDATION_ERROR", "linkedinPdf"),
    ("duplicate", 422, "VALIDATION_ERROR", "templateId"),
    ("extra", 400, "BAD_REQUEST", None),
    ("pdf_as_docx", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("docx_as_pdf", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("empty", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("fake_pdf", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("header_only_pdf", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("zip_as_docx", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("broken_docx_xml", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("linkedin_docx", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("linkedin_header_only", 415, "UNSUPPORTED_FILE_TYPE", None),
    ("large_cv", 413, "FILE_TOO_LARGE", None),
    ("large_linkedin", 413, "FILE_TOO_LARGE", None),
]


@pytest.mark.parametrize("case,status,code,field", INVALID_CASES)
def test_invalid_upload_stores_nothing(
    upload_client: TestClient,
    auth_app: FastAPI,
    storage: MemoryStorage | RustFSStorage,
    submissions: list[IngestedSources],
    case: str,
    status: int,
    code: str,
    field: str | None,
) -> None:
    files = parts()
    if case == "missing_cv":
        files.pop(0)
    elif case == "missing_template":
        files.pop(1)
    elif case in {"bad_template", "unknown_template"}:
        files[1] = (
            "templateId",
            (None, "../classic" if case == "bad_template" else "unknown", "text/plain"),
        )
    elif case == "bad_github":
        files.append(
            ("githubUsername", (None, "https://github.com/user/repo", "text/plain"))
        )
    elif case == "linkedin_text":
        files.append(
            ("linkedinPdf", (None, "https://linkedin.com/in/example", "text/plain"))
        )
    elif case == "duplicate":
        files.append(files[1])
    elif case == "extra":
        files.append(("userId", (None, "someone-else", "text/plain")))
    elif case == "pdf_as_docx":
        files[0] = ("cv", ("cv.docx", PDF, "application/pdf"))
    elif case == "docx_as_pdf":
        files[0] = ("cv", ("cv.pdf", DOCX, "application/pdf"))
    elif case in {"empty", "fake_pdf"}:
        files[0] = (
            "cv",
            ("cv.pdf", b"" if case == "empty" else b"not a PDF", "application/pdf"),
        )
    elif case == "header_only_pdf":
        files[0] = ("cv", ("cv.pdf", b"%PDF-1.7\n", "application/pdf"))
    elif case == "zip_as_docx":
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("test.txt", "not a document")
        files[0] = ("cv", ("cv.docx", buffer.getvalue(), "application/octet-stream"))
    elif case == "broken_docx_xml":
        files[0] = ("cv", ("cv.docx", broken_docx_xml(), "application/octet-stream"))
    elif case == "linkedin_docx":
        files.append(("linkedinPdf", ("profile.pdf", DOCX, "application/pdf")))
    elif case == "linkedin_header_only":
        files.append(
            ("linkedinPdf", ("profile.pdf", b"%PDF-1.7\n", "application/pdf"))
        )
    elif case.startswith("large_"):
        auth_app.state.settings.upload_max_bytes = len(PDF)
        large: FilePart = (
            "cv" if case == "large_cv" else "linkedinPdf",
            ("large.pdf", PDF + b"x", "application/pdf"),
        )
        if case == "large_cv":
            files[0] = large
        else:
            files.append(large)
    response = upload_client.post("/api/jobs", files=files)
    assert response.status_code == status, response.text
    body = ErrorResponse.model_validate(response.json())
    assert body.error.code == code
    assert body.error.requestId == response.headers["X-Request-Id"]
    if field:
        assert body.error.details and field in [
            detail.field for detail in body.error.details
        ]
    assert storage.keys() == []
    assert submissions == []
    if isinstance(storage, MemoryStorage):
        assert storage.writes == 0


@pytest.mark.parametrize("kind,status", [("session", 401), ("csrf", 403)])
def test_security_before_upload(
    upload_client: TestClient,
    storage: MemoryStorage | RustFSStorage,
    kind: str,
    status: int,
) -> None:
    if kind == "session":
        upload_client.cookies.clear()
    else:
        del upload_client.headers["X-CSRF-Token"]
    response = upload_client.post("/api/jobs", files=parts())
    assert response.status_code == status
    assert storage.keys() == []


@pytest.mark.parametrize(
    "body,content_type",
    [
        (b"{}", "application/json"),
        (b"bad", "multipart/form-data"),
        (b"bad", "multipart/form-data; boundary=example"),
        (
            b'--example\r\nContent-Disposition: form-data; name="cv"; '
            b'filename="cv.pdf"\r\n\r\n%PDF-1.7',
            "multipart/form-data; boundary=example",
        ),
    ],
)
def test_malformed_multipart(
    upload_client: TestClient,
    storage: MemoryStorage | RustFSStorage,
    body: bytes,
    content_type: str,
) -> None:
    response = upload_client.post(
        "/api/jobs", content=body, headers={"Content-Type": content_type}
    )
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "BAD_REQUEST"
    assert storage.keys() == []


def test_missing_orchestrator_does_not_store(
    upload_client: TestClient,
    auth_app: FastAPI,
    storage: MemoryStorage | RustFSStorage,
) -> None:
    del auth_app.state.job_creator
    response = upload_client.post("/api/jobs", files=parts())
    assert response.status_code == 503
    assert storage.keys() == []


def test_upload_failure_cleans_attempted_objects(
    upload_client: TestClient,
    auth_app: FastAPI,
    submissions: list[IngestedSources],
) -> None:
    class FailingStorage(MemoryStorage):
        def put(self, key: str, file: BinaryIO, content_type: str) -> None:
            super().put(key, file, content_type)
            if key.endswith("linkedin-profile.pdf"):
                raise OSError("private storage diagnostic")

    storage = FailingStorage()
    auth_app.state.upload_storage = storage
    response = upload_client.post(
        "/api/jobs",
        files=parts() + [("linkedinPdf", ("profile.pdf", LINKEDIN, "application/pdf"))],
    )
    assert response.status_code == 503
    assert storage.keys() == []
    assert submissions == []
    assert "diagnostic" not in response.text


@pytest.mark.parametrize(
    "value",
    [
        "-user",
        "user-",
        "a--b",
        "a" * 40,
        "üser",
        "https://github.com.evil/user",
        "https://user@github.com/name",
        "https://github.com/user?tab=repositories",
        "https://[bad",
        "http://github.com/user",
    ],
)
def test_invalid_github(value: str) -> None:
    assert normalize_github(value) == ""


@pytest.mark.parametrize(
    "value", ["alex-example", " https://github.com/alex-example/ "]
)
def test_normalized_github(value: str) -> None:
    assert normalize_github(value) == "alex-example"


def test_size_boundary_and_chunked_upload(
    upload_client: TestClient,
    auth_app: FastAPI,
    storage: MemoryStorage | RustFSStorage,
) -> None:
    auth_app.state.settings.upload_max_bytes = len(PDF)
    response = upload_client.post("/api/jobs", files=parts())
    assert response.status_code == 202
    previous_keys = storage.keys()

    def chunks() -> Iterator[bytes]:
        yield (
            b'--limit\r\nContent-Disposition: form-data; name="cv"; '
            b'filename="cv.pdf"\r\n\r\n'
        )
        yield PDF
        yield b"x"
        # A request without a closing boundary is still rejected as oversized
        # immediately, before the parser tries to finish or write to S3.

    response = upload_client.post(
        "/api/jobs",
        content=chunks(),
        headers={"Content-Type": "multipart/form-data; boundary=limit"},
    )
    assert response.status_code == 413
    assert storage.keys() == previous_keys
