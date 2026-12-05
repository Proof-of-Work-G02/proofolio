"""Prepare an uploaded CV so the model can read it (AI-10).

``prepare_cv`` looks at the bytes, decides what the file is, rejects files that can never be read
and returns something the LLM client (``proofolio_llm``) accepts as a document:

* PDF  -> sent to the model as it is (``application/pdf``). There is no parsing step and no OCR:
  the model reads every page as an image, so scanned CVs work too.
* DOCX -> converted to plain text (``text/plain``) with headings, bullets and table rows kept as
  simple markers, because the API does not accept Word files.

Every rejection is a ``PermanentError`` with a code from the error-code enum: it is never retried
(Failure Handling Design §2). Messages are user-safe: they can go into ``processing.failed``.
The task text calls the code ``DOCUMENT_UNREADABLE``; that value is not in the enum, so
``SOURCE_UNREADABLE`` (cannot be read) and ``SOURCE_EMPTY`` (nothing in it) are used.

Nothing here logs file content or the file name (both can contain personal data).
"""

from __future__ import annotations

import io
import logging
import os
import zipfile
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from docx import Document as open_docx
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from proofolio_contracts.models import ErrorCode
from proofolio_llm.client import Document
from proofolio_worker.errors import PermanentError
from pypdf import PdfReader

log = logging.getLogger(__name__)

PDF_MEDIA_TYPE = "application/pdf"
TEXT_MEDIA_TYPE = "text/plain"

_PDF_MAGIC = b"%PDF-"
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # old .doc, or a password-protected .docx
_PDF_HEADER_WINDOW = 1024  # the spec allows a few junk bytes before %PDF-

FileKind = Literal["pdf", "docx"]


@dataclass(frozen=True)
class CVPrepareConfig:
    """Limits, from environment variables (names match ``.env.example``).

    The page limit stays under the Claude API limit of 100 pages for models with a context window
    below 1M tokens (600 above). The API byte limit (128 MB) is far above ours.
    """

    max_bytes: int = 10 * 1024 * 1024
    max_pages: int = 30
    max_unpacked_bytes: int = 50 * 1024 * 1024  # DOCX is a zip: guards against zip bombs
    max_text_chars: int = 200_000

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> CVPrepareConfig:
        e = os.environ if env is None else env
        d = cls()

        def num(name: str, default: int) -> int:
            raw = e.get(name, "").strip()
            if not raw:
                return default
            try:
                value = int(raw)
            except ValueError:
                raise ValueError(f"{name} must be a whole number, got {raw!r}") from None
            if value < 1:
                raise ValueError(f"{name} must be at least 1, got {value}")
            return value

        return cls(
            max_bytes=num("CV_MAX_BYTES", d.max_bytes),
            max_pages=num("CV_MAX_PAGES", d.max_pages),
            max_unpacked_bytes=num("CV_MAX_UNPACKED_BYTES", d.max_unpacked_bytes),
            max_text_chars=num("CV_MAX_TEXT_CHARS", d.max_text_chars),
        )


@dataclass(frozen=True)
class PreparedDocument:
    """A CV ready for the model. ``data`` is the original PDF, or the DOCX text as UTF-8."""

    kind: FileKind
    media_type: str
    data: bytes
    page_count: int | None = None  # PDF only
    text_chars: int | None = None  # DOCX only

    def to_document(self, name: str | None = None) -> Document:
        """The ``proofolio_llm`` document to pass to ``generate_json(documents=[...])``."""
        return Document(data=self.data, media_type=self.media_type, name=name)


def _unreadable(message: str) -> PermanentError:
    return PermanentError(ErrorCode.SOURCE_UNREADABLE, message)


def _empty(message: str) -> PermanentError:
    return PermanentError(ErrorCode.SOURCE_EMPTY, message)


def detect_kind(file_bytes: bytes) -> FileKind:
    """Decide the file type from its content. The extension is never used."""
    if _PDF_MAGIC in file_bytes[:_PDF_HEADER_WINDOW]:
        return "pdf"
    if file_bytes.startswith(_ZIP_MAGIC):
        return "docx"  # confirmed (or refused) when it is opened
    if file_bytes.startswith(_OLE_MAGIC):
        raise _unreadable(
            "This Word file is in an old format or is password protected. "
            "Save it as .docx without a password, or as a PDF, and upload it again."
        )
    raise _unreadable("This file is not a PDF or a Word (.docx) document.")


def prepare_cv(
    file_bytes: bytes, filename: str = "", config: CVPrepareConfig | None = None
) -> PreparedDocument:
    """Check an uploaded CV and turn it into something the model can read.

    ``filename`` is only used to log a warning when its extension disagrees with the content.
    Raises ``PermanentError`` (``SOURCE_UNREADABLE`` or ``SOURCE_EMPTY``); never retried.
    """
    cfg = config or CVPrepareConfig.from_env()
    if not file_bytes:
        raise _empty("The uploaded file is empty.")
    if len(file_bytes) > cfg.max_bytes:
        raise _unreadable(
            f"The file is too large ({len(file_bytes) // (1024 * 1024)} MB). "
            f"The limit is {cfg.max_bytes // (1024 * 1024)} MB."
        )
    kind = detect_kind(file_bytes)
    extension = os.path.splitext(filename)[1].lower()
    if extension and extension != f".{kind}":
        log.warning("cv_extension_mismatch", extra={"detected": kind, "extension": extension})

    prepared = _prepare_pdf(file_bytes, cfg) if kind == "pdf" else _prepare_docx(file_bytes, cfg)
    log.info(
        "cv_prepared",
        extra={
            "kind": prepared.kind,
            "bytes": len(file_bytes),
            "pages": prepared.page_count,
            "text_chars": prepared.text_chars,
        },
    )
    return prepared


# --- PDF ----------------------------------------------------------------------------------------


def _prepare_pdf(file_bytes: bytes, cfg: CVPrepareConfig) -> PreparedDocument:
    try:
        reader = PdfReader(io.BytesIO(file_bytes), strict=False)
        if reader.is_encrypted:
            raise _unreadable(
                "This PDF is password protected. Remove the password and upload it again."
            )
        pages = len(reader.pages)
        if pages:
            reader.pages[0]  # parse the first page tree node: catches many broken files
    except PermanentError:
        raise
    except Exception:  # pypdf raises many types (PdfReadError, KeyError, RecursionError...)
        raise _unreadable("This PDF is damaged and could not be opened.") from None
    if pages == 0:
        raise _empty("This PDF has no pages.")
    if pages > cfg.max_pages:
        raise _unreadable(
            f"This PDF has {pages} pages. The limit for a CV is {cfg.max_pages} pages."
        )
    return PreparedDocument(
        kind="pdf", media_type=PDF_MEDIA_TYPE, data=file_bytes, page_count=pages
    )


# --- DOCX ---------------------------------------------------------------------------------------


def _prepare_docx(file_bytes: bytes, cfg: CVPrepareConfig) -> PreparedDocument:
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as archive:
            names = set(archive.namelist())
            unpacked = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile:
        raise _unreadable("This Word file is damaged and could not be opened.") from None
    if "word/document.xml" not in names:
        raise _unreadable("This file is not a PDF or a Word (.docx) document.")
    if unpacked > cfg.max_unpacked_bytes:
        raise _unreadable("This Word file is too large once unpacked.")

    try:
        text = docx_to_text(file_bytes)
    except Exception:  # python-docx / lxml raise many types on broken XML
        raise _unreadable("This Word file is damaged and could not be opened.") from None
    if not text.strip():
        raise _empty("This Word file contains no text.")
    if len(text) > cfg.max_text_chars:
        raise _unreadable("This Word file has too much text for a CV.")
    return PreparedDocument(
        kind="docx", media_type=TEXT_MEDIA_TYPE, data=text.encode("utf-8"), text_chars=len(text)
    )


def docx_to_text(file_bytes: bytes) -> str:
    """Plain text of a .docx with light structure: ``#`` headings, ``-`` bullets, ``a | b`` rows.

    Order follows the document body. Header and footer text (names and contact details often sit
    there) is added before and after. Text boxes and images are not read.
    """
    doc: Any = open_docx(io.BytesIO(file_bytes))
    lines: list[str] = []
    headers: list[str] = []
    footers: list[str] = []
    for section in doc.sections:
        for part, target in ((section.header, headers), (section.footer, footers)):
            for paragraph in part.paragraphs:
                text = paragraph.text.strip()
                if text and text not in target:
                    target.append(text)
    lines.extend(headers)
    for block in _iter_blocks(doc):
        if isinstance(block, Paragraph):
            line = _paragraph_line(block)
            if line:
                lines.append(line)
        else:
            lines.extend(_table_lines(block))
    lines.extend(f for f in footers if f not in headers)
    return "\n".join(lines).strip() + "\n"


def _iter_blocks(doc: Any) -> Iterator[Paragraph | Table]:
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def _paragraph_line(paragraph: Paragraph) -> str:
    text = " ".join(paragraph.text.split())
    if not text:
        return ""
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    lowered = style.lower()
    if lowered == "title":
        return f"# {text}"
    if lowered.startswith("heading"):
        digits = "".join(ch for ch in lowered if ch.isdigit())
        level = min(int(digits), 6) if digits else 1
        return f"{'#' * level} {text}"
    if lowered.startswith("list number"):
        return f"{_indent(paragraph)}1. {text}"
    p_pr = paragraph._p.pPr
    if lowered.startswith("list") or (p_pr is not None and p_pr.numPr is not None):
        return f"{_indent(paragraph)}- {text}"
    return text


def _indent(paragraph: Paragraph) -> str:
    num_pr: Any = paragraph._p.pPr.numPr if paragraph._p.pPr is not None else None
    if num_pr is not None and num_pr.ilvl is not None:
        return "  " * int(num_pr.ilvl.val)
    return ""


def _table_lines(table: Table) -> list[str]:
    rows: list[str] = []
    for row in table.rows:
        cells: list[str] = []
        previous: Any = None
        for cell in row.cells:
            if previous is not None and cell._tc is previous:
                continue  # a merged cell shows up once per column it spans
            previous = cell._tc
            cells.append(_cell_text(cell))
        if any(cells):
            rows.append(" | ".join(cells))
    return rows


def _cell_text(cell: _Cell) -> str:
    parts = [" ".join(p.text.split()) for p in cell.paragraphs]
    return "; ".join(p for p in parts if p)
