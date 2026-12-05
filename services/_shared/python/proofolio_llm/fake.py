"""Fake clients for tests and containers without an API key."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from proofolio_contracts.models import ErrorCode
from proofolio_llm.client import Document, SchemaViolation, output_invalid, parse_and_validate
from proofolio_llm.config import LLMConfig, ModelRole
from proofolio_llm.schema import bundle_schema, find_contracts_dir
from proofolio_worker.errors import PermanentError


@dataclass(frozen=True)
class Call:
    """What a test can assert about one ``generate_json`` call."""

    prompt: str
    schema: dict[str, Any]
    documents: tuple[Document, ...]
    model_role: ModelRole
    system: str | None


class FakeLLMClient:
    """Returns queued responses in order. Queue an ``Exception`` to make that call raise it.

    ``FakeLLMClient([{"a": 1}, PermanentError(ErrorCode.AI_OUTPUT_INVALID, "x")])``.
    It does not validate the responses: the test decides what comes back. Every call is kept in
    ``calls``. An empty queue raises ``AssertionError`` so a test cannot silently call too often.
    """

    def __init__(self, responses: Sequence[dict[str, Any] | Exception] = ()) -> None:
        self._queue: list[dict[str, Any] | Exception] = list(responses)
        self.calls: list[Call] = []

    def queue(self, response: dict[str, Any] | Exception) -> None:
        self._queue.append(response)

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        documents: Sequence[Document] | None = None,
        model_role: ModelRole = "extraction",
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append(Call(prompt, schema, tuple(documents or ()), model_role, system))
        if not self._queue:
            raise AssertionError("FakeLLMClient: no queued response left")
        item = self._queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return copy.deepcopy(item)


class FixtureLLMClient:
    """``LLM_PROVIDER=fake``: deterministic, no key, no network.

    Answers with the valid example that belongs to the requested schema: the schema's ``$id``
    ``.../extraction/cv-result.schema.json`` -> ``contracts/examples/cv-result.json``. Point
    ``LLM_FAKE_FIXTURES_DIR`` at another folder of ``<schema-name>.json`` files to override.
    The answer is validated like a real one, so a stale fixture fails loudly.
    """

    def __init__(self, config: LLMConfig | None = None) -> None:
        self._cfg = config or LLMConfig(provider="fake")
        self.calls: list[Call] = []

    def _fixture_path(self, schema: dict[str, Any]) -> Path:
        schema_id = str(schema.get("$id", ""))
        name = schema_id.rsplit("/", 1)[-1].removesuffix(".schema.json")
        if not name:
            raise PermanentError(
                ErrorCode.INTERNAL_ERROR,
                "fake LLM needs a schema with an $id to pick a fixture (use load_schema())",
            )
        folder = (
            Path(self._cfg.fake_fixtures_dir)
            if self._cfg.fake_fixtures_dir
            else find_contracts_dir(self._cfg.contracts_dir) / "examples"
        )
        return folder / f"{name}.json"

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        documents: Sequence[Document] | None = None,
        model_role: ModelRole = "extraction",
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append(Call(prompt, schema, tuple(documents or ()), model_role, system))
        path = self._fixture_path(schema)
        if not path.is_file():
            raise PermanentError(ErrorCode.INTERNAL_ERROR, f"no fake fixture {path.name}")
        text = path.read_text(encoding="utf-8")
        validator = Draft202012Validator(bundle_schema(schema, self._cfg.contracts_dir))
        try:
            return parse_and_validate(text, validator)
        except SchemaViolation as bad:
            raise output_invalid(f"fixture {path.name}: {bad.reason}", 1) from None
