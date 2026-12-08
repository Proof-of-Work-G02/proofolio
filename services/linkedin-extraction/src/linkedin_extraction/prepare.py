"""Validate the PDF container and pass its original bytes to the shared LLM client."""

from __future__ import annotations

import io
from dataclasses import dataclass

from proofolio_contracts.models import ErrorCode
from proofolio_llm import Document
from proofolio_worker import PermanentError
from pypdf import PdfReader


@dataclass(frozen=True)
class LinkedInPrepareConfig:
    # Same conservative PDF defaults as AI-10; no new environment keys.
    max_bytes: int = 10 * 1024 * 1024
    max_pages: int = 30

    def __post_init__(self) -> None:
        if self.max_bytes < 1 or self.max_pages < 1:
            raise ValueError("PDF limits must be positive")


def prepare_linkedin_pdf(data: bytes, config: LinkedInPrepareConfig | None = None) -> Document:
    """Reject unreadable files before the model call; no OCR or text conversion."""
    cfg = config or LinkedInPrepareConfig()
    if not data:
        raise PermanentError(ErrorCode.SOURCE_EMPTY, "The uploaded file is empty.")
    if len(data) > cfg.max_bytes:
        raise PermanentError(ErrorCode.SOURCE_UNREADABLE, "The LinkedIn PDF is too large.")
    if b"%PDF-" not in data[:1024]:
        raise PermanentError(ErrorCode.SOURCE_UNREADABLE, "The uploaded file is not a PDF.")
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise PermanentError(ErrorCode.SOURCE_UNREADABLE, "The PDF is password protected.")
        pages = len(reader.pages)
        if pages:
            reader.pages[0]
    except PermanentError:
        raise
    except Exception:
        raise PermanentError(
            ErrorCode.SOURCE_UNREADABLE, "The LinkedIn PDF could not be opened."
        ) from None
    if not pages:
        raise PermanentError(ErrorCode.SOURCE_EMPTY, "The PDF has no pages.")
    if pages > cfg.max_pages:
        raise PermanentError(ErrorCode.SOURCE_UNREADABLE, "The LinkedIn PDF has too many pages.")
    return Document(data=data, media_type="application/pdf", name="linkedin")
