"""CV bytes -> ``CVExtractionResult`` (AI-11).

The model is asked for the ``profile`` only. The envelope (``schemaVersion``, ``jobId``,
``taskId``, ``sourceType``) is added here, in code: asked in the prompt, the model sometimes
forgot it and every retry failed (AI-10 smoke test). Because the ids come from the request and
not from the model, the document cannot change them either.
"""

from __future__ import annotations

import logging
from typing import Any

from jsonschema import Draft202012Validator
from proofolio_contracts.models import ErrorCode
from proofolio_llm import LLMClient, bundle_schema, load_schema
from proofolio_worker.errors import PermanentError

from cv_extraction.prepare import CVPrepareConfig, prepare_cv
from cv_extraction.prompt import PROMPT, SYSTEM

log = logging.getLogger(__name__)


class CvExtractor:
    def __init__(self, llm: LLMClient, prepare_config: CVPrepareConfig | None = None) -> None:
        self._llm = llm
        self._prepare_config = prepare_config
        self._profile_schema = load_schema("profile/professional-profile")
        self._result_validator = Draft202012Validator(
            bundle_schema(load_schema("extraction/cv-result"))
        )

    def extract(
        self, data: bytes, *, job_id: str, task_id: str, filename: str = ""
    ) -> dict[str, Any]:
        """Return a valid ``CVExtractionResult``. Raises ``PermanentError`` or a transient error.

        ``PermanentError`` codes: ``SOURCE_UNREADABLE`` / ``SOURCE_EMPTY`` (the file),
        ``AI_OUTPUT_INVALID`` (the model never produced a valid profile).
        """
        prepared = prepare_cv(data, filename, self._prepare_config)
        profile = self._llm.generate_json(
            PROMPT,
            self._profile_schema,
            documents=[prepared.to_document(name="cv")],
            model_role="extraction",
            system=SYSTEM,
        )
        result: dict[str, Any] = {
            "schemaVersion": 1,
            "jobId": job_id,
            "taskId": task_id,
            "sourceType": "CV",
            "profile": profile,
        }
        errors = sorted(self._result_validator.iter_errors(result), key=lambda e: str(e.path))
        if errors:
            # Paths only: the messages contain personal data from the CV.
            where = "; ".join("/" + "/".join(map(str, e.absolute_path)) for e in errors[:3])
            raise PermanentError(
                ErrorCode.AI_OUTPUT_INVALID,
                f"the extracted result does not match the contract ({len(errors)} error(s): "
                f"{where})",
            )
        return result
