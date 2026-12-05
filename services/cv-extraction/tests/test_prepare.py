"""AI-10 acceptance tests: valid fixtures prepare, unreadable files fail with a permanent error."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from docx import Document as new_docx
from proofolio_contracts.models import ErrorCode
from proofolio_llm import Document
from proofolio_worker import PermanentError, TransientError
from pypdf import PdfWriter

from cv_extraction import CVPrepareConfig, PreparedDocument, prepare_cv
from cv_extraction.prepare import docx_to_text

FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures"
MANIFEST = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
CV_CASES: list[dict[str, Any]] = MANIFEST["cv"]
SUCCESS = [c for c in CV_CASES if c["outcome"] == "SUCCESS"]
FAILED = [c for c in CV_CASES if c["outcome"] == "FAILED"]
CFG = CVPrepareConfig()


def read(case: dict[str, Any]) -> bytes:
    data: bytes = (FIXTURES / case["input"]).read_bytes()
    return data


def pdf_bytes(pages: int, *, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    if password:
        writer.encrypt(password)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def docx_bytes(build: Any = None) -> bytes:
    doc = new_docx()
    if build:
        build(doc)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def rejected(data: bytes, code: ErrorCode, cfg: CVPrepareConfig = CFG, name: str = "") -> str:
    with pytest.raises(PermanentError) as info:
        prepare_cv(data, name, cfg)
    assert info.value.code is code
    assert not isinstance(info.value, TransientError)  # never retried
    return info.value.message


# --- valid fixtures -----------------------------------------------------------------------------


def test_manifest_has_the_cases_this_file_relies_on() -> None:
    assert len(SUCCESS) == 7 and len(FAILED) == 1  # 7 readable CVs (one scanned), 1 encrypted


@pytest.mark.parametrize("case", SUCCESS, ids=[c["id"] for c in SUCCESS])
def test_every_valid_fixture_prepares(case: dict[str, Any]) -> None:
    data = read(case)
    prepared = prepare_cv(data, Path(case["input"]).name)
    if case["format"] == "pdf":
        assert prepared.kind == "pdf"
        assert prepared.media_type == "application/pdf"
        assert prepared.data == data  # untouched: no parsing step
        assert prepared.page_count and prepared.page_count >= 1
    else:
        assert prepared.kind == "docx"
        assert prepared.media_type == "text/plain"
        text = prepared.data.decode("utf-8")
        assert prepared.text_chars == len(text)
        expected = json.loads((FIXTURES / case["expected"]).read_text(encoding="utf-8"))
        assert expected["profile"]["fullName"] in text


def test_scanned_pdf_is_accepted_without_a_text_layer() -> None:
    case = next(c for c in SUCCESS if "scanned" in c["traits"])
    prepared = prepare_cv(read(case), "scan.pdf")
    assert prepared.kind == "pdf"


def test_to_document_gives_the_llm_client_input() -> None:
    case = next(c for c in SUCCESS if c["format"] == "docx")
    document = prepare_cv(read(case), "cv.docx").to_document(name="cv")
    assert isinstance(document, Document)
    assert document.media_type == "text/plain" and document.name == "cv"


def test_detection_ignores_the_file_name() -> None:
    pdf = read(next(c for c in SUCCESS if c["format"] == "pdf"))
    docx = read(next(c for c in SUCCESS if c["format"] == "docx"))
    assert prepare_cv(pdf, "resume.docx").kind == "pdf"
    assert prepare_cv(docx, "resume.pdf").kind == "docx"
    assert prepare_cv(pdf, "").kind == "pdf"


# --- unreadable files ---------------------------------------------------------------------------


def test_encrypted_pdf_fixture_is_rejected() -> None:
    case = next(c for c in FAILED if "encrypted" in c["traits"])
    message = rejected(read(case), ErrorCode.SOURCE_UNREADABLE)
    assert "password" in message


def test_pdf_encrypted_with_an_empty_user_password_is_rejected() -> None:
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("", owner_password="owner")
    out = io.BytesIO()
    writer.write(out)
    rejected(out.getvalue(), ErrorCode.SOURCE_UNREADABLE)


def test_truncated_pdf_is_rejected() -> None:
    data = read(next(c for c in SUCCESS if c["format"] == "pdf" and "scanned" not in c["traits"]))
    rejected(data[: len(data) // 3], ErrorCode.SOURCE_UNREADABLE)


def test_pdf_header_followed_by_garbage_is_rejected() -> None:
    rejected(b"%PDF-1.7\n" + b"\x00\xff garbage" * 50, ErrorCode.SOURCE_UNREADABLE)


@pytest.mark.parametrize(
    "data",
    [b"hello, this is plain text", bytes(range(256)) * 4, b"\x89PNG\r\n\x1a\n" + b"0" * 100],
    ids=["text", "random-bytes", "png"],
)
def test_files_that_are_not_pdf_or_docx_are_rejected(data: bytes) -> None:
    rejected(data, ErrorCode.SOURCE_UNREADABLE, name="cv.pdf")  # the extension does not help


def test_corrupt_docx_zip_is_rejected() -> None:
    data = read(next(c for c in SUCCESS if c["format"] == "docx"))
    rejected(data[: len(data) // 2], ErrorCode.SOURCE_UNREADABLE)


def test_zip_that_is_not_a_word_document_is_rejected() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("xl/workbook.xml", "<x/>")
    rejected(out.getvalue(), ErrorCode.SOURCE_UNREADABLE)


def test_docx_with_broken_xml_is_rejected() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", "<w:document><unclosed>")
    rejected(out.getvalue(), ErrorCode.SOURCE_UNREADABLE)


def test_old_word_or_password_protected_docx_is_rejected() -> None:
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
    assert "password" in rejected(ole, ErrorCode.SOURCE_UNREADABLE, name="cv.docx")


# --- empty files --------------------------------------------------------------------------------


def test_zero_bytes_is_empty() -> None:
    rejected(b"", ErrorCode.SOURCE_EMPTY)


def test_pdf_without_pages_is_empty() -> None:
    rejected(pdf_bytes(0), ErrorCode.SOURCE_EMPTY)


def test_docx_without_text_is_empty() -> None:
    rejected(docx_bytes(), ErrorCode.SOURCE_EMPTY)
    rejected(docx_bytes(lambda d: d.add_paragraph("   ")), ErrorCode.SOURCE_EMPTY)


# --- size and page guards -----------------------------------------------------------------------


def test_size_guard() -> None:
    data = pdf_bytes(1)
    cfg = CVPrepareConfig(max_bytes=len(data))
    assert prepare_cv(data, "", cfg).page_count == 1  # exactly at the limit passes
    message = rejected(data + b"0", ErrorCode.SOURCE_UNREADABLE, cfg)
    assert "too large" in message


def test_page_guard() -> None:
    cfg = CVPrepareConfig(max_pages=3)
    assert prepare_cv(pdf_bytes(3), "", cfg).page_count == 3
    message = rejected(pdf_bytes(4), ErrorCode.SOURCE_UNREADABLE, cfg)
    assert "4 pages" in message


def test_docx_unpacked_size_guard() -> None:
    data = docx_bytes(lambda d: d.add_paragraph("Hello"))
    rejected(data, ErrorCode.SOURCE_UNREADABLE, CVPrepareConfig(max_unpacked_bytes=100))


def test_docx_text_length_guard() -> None:
    data = docx_bytes(lambda d: d.add_paragraph("x" * 500))
    rejected(data, ErrorCode.SOURCE_UNREADABLE, CVPrepareConfig(max_text_chars=100))


# --- DOCX structure -----------------------------------------------------------------------------


def test_docx_structure_is_kept() -> None:
    def build(doc: Any) -> None:
        doc.add_heading("Jane Doe", level=0)
        doc.add_heading("Experience", level=2)
        doc.add_paragraph("Built things at Example Corp.")
        doc.add_paragraph("Led a team", style="List Bullet")
        doc.add_paragraph("Shipped a product", style="List Bullet")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "Python"
        table.cell(0, 1).text = "Expert"
        table.cell(1, 0).text = "SQL"
        table.cell(1, 1).text = "Good"
        doc.add_paragraph("After the table")

    text = docx_to_text(docx_bytes(build))
    assert text.splitlines() == [
        "# Jane Doe",
        "## Experience",
        "Built things at Example Corp.",
        "- Led a team",
        "- Shipped a product",
        "Python | Expert",
        "SQL | Good",
        "After the table",
    ]


def test_docx_merged_cells_appear_once_and_header_footer_are_included() -> None:
    def build(doc: Any) -> None:
        doc.sections[0].header.paragraphs[0].text = "jane@example.com"
        doc.sections[0].footer.paragraphs[0].text = "Page footer"
        doc.add_paragraph("Body")
        table = doc.add_table(rows=1, cols=3)
        merged = table.cell(0, 0).merge(table.cell(0, 1))
        merged.text = "Wide"
        table.cell(0, 2).text = "Narrow"

    lines = docx_to_text(docx_bytes(build)).splitlines()
    assert lines == ["jane@example.com", "Body", "Wide | Narrow", "Page footer"]


def test_heading_levels() -> None:
    def build(doc: Any) -> None:
        doc.add_heading("Two", level=2)
        doc.add_heading("Three", level=3)

    assert docx_to_text(docx_bytes(build)).splitlines() == ["## Two", "### Three"]


# --- config -------------------------------------------------------------------------------------


def test_config_defaults_and_env() -> None:
    assert CVPrepareConfig.from_env({}) == CVPrepareConfig()
    cfg = CVPrepareConfig.from_env({"CV_MAX_BYTES": "1000", "CV_MAX_PAGES": " 5 "})
    assert (cfg.max_bytes, cfg.max_pages) == (1000, 5)
    assert CVPrepareConfig().max_pages <= 100  # API limit for models below a 1M context


@pytest.mark.parametrize("value", ["abc", "0", "-3"])
def test_config_rejects_bad_numbers(value: str) -> None:
    with pytest.raises(ValueError, match="CV_MAX_PAGES"):
        CVPrepareConfig.from_env({"CV_MAX_PAGES": value})


def test_prepared_document_is_immutable() -> None:
    prepared = PreparedDocument(kind="pdf", media_type="application/pdf", data=b"x")
    with pytest.raises(AttributeError):
        prepared.kind = "docx"  # type: ignore[misc]
