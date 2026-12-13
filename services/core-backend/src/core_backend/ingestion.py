"""Upload validation and private source storage for job creation."""

import logging
import re
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID, uuid4
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request
from proofolio_contracts.models import CreateJobResponse, Detail, ErrorCode
from pypdf import PdfReader
from python_multipart.exceptions import MultipartParseError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.responses import JSONResponse

from core_backend.auth import require_user
from core_backend.config import Settings
from core_backend.db_models import User
from core_backend.errors import error_response
from core_backend.upload_storage import UploadStorage, get_upload_storage

router = APIRouter()
logger = logging.getLogger(__name__)
GITHUB_USERNAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
TEMPLATE_ID = re.compile(r"[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?")
PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCX_MAX_UNPACKED_BYTES = 50 * 1024 * 1024  # Match the CV extraction worker's default.
PACKAGE_NS = "http://schemas.openxmlformats.org/package/2006"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


@dataclass(frozen=True)
class IngestedSources:
    """Internal handoff, with keys relative to the configured uploads bucket."""

    user_id: UUID
    job_id: UUID
    template_id: str
    cv_s3_key: str
    github_username: str | None
    linkedin_s3_key: str | None


JobCreator = Callable[[IngestedSources], CreateJobResponse]


def get_job_creator(request: Request) -> JobCreator | None:
    return getattr(request.app.state, "job_creator", None)


def template_exists(template_id: str) -> bool:
    """BE-13 replaces this isolated stub with the bundled registry lookup."""
    return template_id in {"classic", "minimal"}


class InvalidFields(Exception):
    def __init__(self, details: list[Detail]) -> None:
        self.details = details


async def handle_invalid_fields(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, InvalidFields):
        raise exc
    return error_response(
        422,
        ErrorCode.VALIDATION_ERROR,
        "Invalid request fields.",
        details=exc.details,
    )


class UploadParser(MultiPartParser):
    """Bound files while streaming, including requests without Content-Length."""

    def __init__(self, request: Request, limit: int) -> None:
        self.limit = limit
        self.part_bytes = 0
        self.finished = False
        super().__init__(
            request.headers,
            self.bounded_stream(request),
            max_files=2,
            max_fields=2,
            max_part_size=4096,
        )

    async def bounded_stream(self, request: Request) -> AsyncGenerator[bytes, None]:
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            # Two files plus a bounded allowance for fields, headers and boundaries.
            if total > 2 * self.limit + 64 * 1024:
                raise HTTPException(413)
            yield chunk

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.part_bytes += end - start
        if self._current_part.file is not None and self.part_bytes > self.limit:
            raise HTTPException(413)
        super().on_part_data(data, start, end)

    def on_end(self) -> None:
        self.finished = True

    async def parse(self) -> FormData:
        try:
            form = await super().parse()
            if not self.finished:
                raise HTTPException(400)
            return form
        except BaseException:
            # Also clean up on disconnect, cancellation and limit exceptions.
            for file in self._files_to_close_on_error:
                file.close()
            raise


def normalize_github(value: str) -> str:
    value = value.strip()
    if value.startswith("https://"):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return ""
        if (
            parsed.netloc.lower() != "github.com"
            or parsed.query
            or parsed.fragment
            or not re.fullmatch(r"/[^/]+/?", parsed.path)
        ):
            return ""
        value = parsed.path.strip("/")
    return value if GITHUB_USERNAME.fullmatch(value) else ""


def validate_fields(
    form: FormData,
) -> tuple[UploadFile, str, str | None, UploadFile | None]:
    details: list[Detail] = []
    allowed = {"cv", "templateId", "githubUsername", "linkedinPdf"}
    if set(form) - allowed:
        raise HTTPException(400)
    for field in allowed:
        if len(form.getlist(field)) > 1:
            details.append(Detail(field=field, message="Supply this field only once."))
    cv, template = form.get("cv"), form.get("templateId")
    github, linkedin = form.get("githubUsername"), form.get("linkedinPdf")
    if not isinstance(cv, UploadFile) or not cv.filename:
        details.append(Detail(field="cv", message="A CV file is required."))
    if not isinstance(template, str) or not TEMPLATE_ID.fullmatch(template):
        details.append(
            Detail(field="templateId", message="A template slug is required.")
        )
    username = None
    if github is not None:
        username = normalize_github(github) if isinstance(github, str) else ""
        if not username:
            details.append(
                Detail(field="githubUsername", message="Invalid GitHub profile.")
            )
    if linkedin is not None and (
        not isinstance(linkedin, UploadFile) or not linkedin.filename
    ):
        details.append(Detail(field="linkedinPdf", message="Supply a PDF file."))
    if details:
        raise InvalidFields(details)
    assert isinstance(cv, UploadFile) and isinstance(template, str)
    assert linkedin is None or isinstance(linkedin, UploadFile)
    return cv, template, username, linkedin


def document_type(upload: UploadFile, pdf_only: bool = False) -> tuple[str, str]:
    """Identify a readable document container without trusting client metadata."""
    file = upload.file
    file.seek(0)
    signature = file.read(8)
    extension = ""
    if re.match(rb"%PDF-[12]\.[0-9]", signature):
        try:
            reader = PdfReader(file, strict=False)
            # Password protection is reported by the extraction worker. A damaged
            # page tree is an invalid upload and must not reach storage.
            if reader.is_encrypted:
                extension = ".pdf"
            elif len(reader.pages):
                reader.pages[0]
                extension = ".pdf"
        except Exception:
            pass
    elif not pdf_only and signature.startswith(b"PK\x03\x04"):
        try:
            with ZipFile(file) as archive:
                infos = archive.infolist()
                names = [info.filename for info in infos]
                required = {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
                if required.issubset(names) and all(
                    names.count(n) == 1 for n in required
                ) and sum(info.file_size for info in infos) <= DOCX_MAX_UNPACKED_BYTES:
                    # Check CRCs and the Office package's required XML parts.
                    if archive.testzip() is not None:
                        raise BadZipFile("Damaged DOCX member")
                    for name in ("[Content_Types].xml", "_rels/.rels"):
                        if archive.getinfo(name).file_size > 64 * 1024:
                            raise ValueError("Oversized DOCX declaration")
                    manifest_xml = archive.read("[Content_Types].xml")
                    rels_xml = archive.read("_rels/.rels")
                    document_xml = archive.read("word/document.xml")
                    if any(
                        token in xml
                        for xml in (manifest_xml, rels_xml, document_xml)
                        for token in (b"<!DOCTYPE", b"<!ENTITY")
                    ):
                        raise ValueError("Invalid DOCX XML declaration")
                    manifest = ElementTree.fromstring(manifest_xml)
                    rels = ElementTree.fromstring(rels_xml)
                    document = ElementTree.fromstring(document_xml)
                    has_content_type = any(
                        item.tag == f"{{{PACKAGE_NS}/content-types}}Override"
                        and item.get("PartName") == "/word/document.xml"
                        and item.get("ContentType") == DOCX_TYPE + ".main+xml"
                        for item in manifest
                    )
                    has_document_relation = any(
                        item.tag == f"{{{PACKAGE_NS}/relationships}}Relationship"
                        and item.get("Type")
                        == f"{OFFICE_REL_NS}/officeDocument"
                        and item.get("Target")
                        in {"word/document.xml", "/word/document.xml"}
                        for item in rels
                    )
                    if (
                        has_content_type
                        and has_document_relation
                        and document.tag == f"{{{WORD_NS}}}document"
                        and document.find(f"{{{WORD_NS}}}body") is not None
                    ):
                        extension = ".docx"
        except (
            BadZipFile,
            ValueError,
            RuntimeError,
            OSError,
            NotImplementedError,
            ElementTree.ParseError,
        ):
            pass
    file.seek(0)
    if not extension or PurePath(upload.filename or "").suffix.lower() != extension:
        raise HTTPException(415)
    return extension, PDF_TYPE if extension == ".pdf" else DOCX_TYPE


def store_sources(
    storage: UploadStorage,
    user_id: UUID,
    template: str,
    github: str | None,
    cv: UploadFile,
    cv_type: tuple[str, str],
    linkedin: UploadFile | None,
) -> IngestedSources:
    job_id = uuid4()
    prefix = f"{user_id}/{job_id}"
    cv_key = f"{prefix}/cv{cv_type[0]}"
    linkedin_key = f"{prefix}/linkedin-profile.pdf" if linkedin else None
    attempted: list[str] = []
    try:
        attempted.append(cv_key)
        storage.put(cv_key, cv.file, cv_type[1])
        if linkedin and linkedin_key:
            attempted.append(linkedin_key)
            storage.put(linkedin_key, linkedin.file, PDF_TYPE)
    except Exception:
        # Include the failed PUT: a timeout may occur after S3 stored the object.
        for key in attempted:
            try:
                storage.delete(key)
            except Exception:
                logger.error(
                    "Upload cleanup failed", extra={"event": "upload.cleanup_failed"}
                )
        raise HTTPException(503) from None
    return IngestedSources(user_id, job_id, template, cv_key, github, linkedin_key)


@router.post("/api/jobs", status_code=202, response_model=CreateJobResponse)
async def upload_job(
    request: Request,
    user: Annotated[User, Depends(require_user)],
    creator: Annotated[JobCreator | None, Depends(get_job_creator)],
) -> CreateJobResponse:
    settings: Settings = request.app.state.settings
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "multipart/form-data"
    ):
        raise HTTPException(400)
    try:
        form = await UploadParser(request, settings.upload_max_bytes).parse()
    except (MultiPartException, MultipartParseError):
        raise HTTPException(400) from None
    try:
        cv, template, github, linkedin = validate_fields(form)
        if not template_exists(template):
            raise HTTPException(400)
        cv_type = await run_in_threadpool(document_type, cv)
        if linkedin:
            await run_in_threadpool(document_type, linkedin, True)
        if creator is None:
            raise HTTPException(503)
        storage = await run_in_threadpool(get_upload_storage, request)
        sources = await run_in_threadpool(
            store_sources, storage, user.id, template, github, cv, cv_type, linkedin
        )
        # After handoff, the outbox owns recovery. Do not delete files on an ambiguous
        # commit failure: a durable job may already refer to them.
        return await run_in_threadpool(creator, sources)
    finally:
        await form.close()
