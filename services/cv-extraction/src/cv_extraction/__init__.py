"""CV Extraction Service (AI-10: document preparation; later tasks add the worker)."""

from cv_extraction.prepare import (
    CVPrepareConfig,
    PreparedDocument,
    prepare_cv,
)

__all__ = ["CVPrepareConfig", "PreparedDocument", "prepare_cv"]
