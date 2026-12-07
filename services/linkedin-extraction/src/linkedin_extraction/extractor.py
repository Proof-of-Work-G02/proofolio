"""LinkedIn PDF bytes -> validated LinkedInExtractionResult (AI-12)."""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator
from proofolio_contracts.models import ErrorCode
from proofolio_llm import LLMClient, bundle_schema, load_schema
from proofolio_worker import PermanentError

from linkedin_extraction.prepare import LinkedInPrepareConfig, prepare_linkedin_pdf
from linkedin_extraction.prompt import PROMPT, SYSTEM


class LinkedInExtractor:
    def __init__(self, llm: LLMClient, prepare_config: LinkedInPrepareConfig | None = None) -> None:
        self._llm = llm
        self._prepare_config = prepare_config
        self._profile_schema = load_schema("profile/professional-profile")
        self._result_validator = Draft202012Validator(
            bundle_schema(load_schema("extraction/linkedin-result"))
        )

    def extract(
        self, data: bytes, *, job_id: str, task_id: str, filename: str = ""
    ) -> dict[str, Any]:
        # The content, not the filename or extension, determines the document type.
        document = prepare_linkedin_pdf(data, self._prepare_config)
        profile = self._llm.generate_json(
            PROMPT,
            self._profile_schema,
            documents=[document],
            model_role="extraction",
            system=SYSTEM,
        )
        # The canonical profile allows {}; use it as an internal classification signal.
        if profile == {}:
            raise PermanentError(
                ErrorCode.SOURCE_UNREADABLE,
                "The uploaded PDF is not a readable LinkedIn profile.",
            )
        result: dict[str, Any] = {
            "schemaVersion": 1,
            "jobId": job_id,
            "taskId": task_id,
            "sourceType": "LINKEDIN",
            "profile": profile,
        }
        errors = sorted(self._result_validator.iter_errors(result), key=lambda e: str(e.path))
        if errors:
            # Never include field values from a personal document in an error message.
            raise PermanentError(
                ErrorCode.AI_OUTPUT_INVALID,
                f"The extracted result does not match the contract ({len(errors)} error(s)).",
            )
        return result
