"""The interface every service codes against."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from jsonschema import Draft202012Validator, ValidationError

from proofolio_contracts.models import ErrorCode
from proofolio_llm.config import ModelRole
from proofolio_worker.errors import PermanentError


@dataclass(frozen=True)
class Document:
    """A file handed to the model as native input (no separate PDF parser).

    ``application/pdf`` goes in as a PDF document block; ``text/plain`` as a text document.
    """

    data: bytes
    media_type: str = "application/pdf"
    name: str | None = None


@runtime_checkable
class LLMClient(Protocol):
    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        documents: Sequence[Document] | None = None,
        model_role: ModelRole = "extraction",
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        """Ask the model for JSON matching ``schema`` and return it, already validated.

        ``schema`` is a contract JSON Schema (``$ref`` allowed, see ``load_schema``). ``system`` is
        the long, stable instruction text; it is cached by the provider. Raises
        ``PermanentError`` (enum code) or ``LLMTransientError``; never returns invalid data.
        """
        ...


class SchemaViolation(Exception):
    """The model's answer is not valid. ``reason`` never contains values from the answer."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _describe(error: ValidationError) -> str:
    where = f"/{'/'.join(map(str, error.absolute_path))}"
    if error.validator == "required":
        # jsonschema reports one error per missing property: "'jobId' is a required property".
        name = error.message.split("'")[1] if error.message.count("'") >= 2 else "?"
        return f"{where} (required: {name})"
    return f"{where} ({error.validator})"


def parse_and_validate(text: str, validator: Draft202012Validator) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):  # a model answering without structured output may add a fence
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        data = json.loads(text)
    except ValueError:
        raise SchemaViolation("answer is not valid JSON") from None
    if not isinstance(data, dict):
        raise SchemaViolation("answer is not a JSON object")
    errors = sorted(validator.iter_errors(data), key=lambda e: list(map(str, e.absolute_path)))
    if errors:
        # Paths and keywords only: the messages contain personal data from the CV.
        # A missing property is named: that is a schema field name, never CV content.
        shown = [_describe(e) for e in errors[:3]]
        raise SchemaViolation(f"{len(errors)} schema error(s), first: {'; '.join(shown)}")
    return data


def output_invalid(reason: str, attempts: int) -> PermanentError:
    return PermanentError(
        ErrorCode.AI_OUTPUT_INVALID,
        f"model output failed schema validation after {attempts} attempt(s): {reason}",
    )
