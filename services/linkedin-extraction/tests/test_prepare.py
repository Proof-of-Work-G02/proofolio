from __future__ import annotations

import io
from typing import Any

import pytest
from proofolio_contracts.models import ErrorCode
from proofolio_worker import PermanentError
from pypdf import PdfWriter

from linkedin_extraction import LinkedInPrepareConfig, prepare_linkedin_pdf
from tests.support import FIXTURES, MANIFEST


@pytest.mark.parametrize("case", MANIFEST["linkedin"], ids=[c["id"] for c in MANIFEST["linkedin"]])
def test_original_pdf_is_preserved(case: dict[str, Any]) -> None:
    data = (FIXTURES / case["input"]).read_bytes()
    document = prepare_linkedin_pdf(data)
    assert document.data == data
    assert document.media_type == "application/pdf"
    assert document.name == "linkedin"


@pytest.mark.parametrize("data", [b"ordinary text", b"%PDF-1.7\ninvalid", b"PK\x03\x04"])
def test_invalid_file(data: bytes) -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(data)
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE


def test_empty_file() -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(b"")
    assert err.value.code is ErrorCode.SOURCE_EMPTY


def make_pdf(pages: int, *, encrypted: bool = False) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=100, height=100)
    if encrypted:
        writer.encrypt("password")
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def test_pdf_without_pages() -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(make_pdf(0))
    assert err.value.code is ErrorCode.SOURCE_EMPTY


def test_encrypted_pdf() -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(make_pdf(1, encrypted=True))
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE


def test_page_limit() -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(make_pdf(2), LinkedInPrepareConfig(max_pages=1))
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE


def test_byte_limit() -> None:
    with pytest.raises(PermanentError) as err:
        prepare_linkedin_pdf(make_pdf(1), LinkedInPrepareConfig(max_bytes=1))
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE
