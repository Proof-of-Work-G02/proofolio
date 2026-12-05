"""``LLMClient`` implemented with the official Anthropic Python SDK."""

from __future__ import annotations

import base64
import json
import logging
import random
import time
from collections.abc import Callable, Sequence
from typing import Any

import anthropic
from jsonschema import Draft202012Validator

from proofolio_contracts.models import ErrorCode
from proofolio_llm.client import Document, SchemaViolation, output_invalid, parse_and_validate
from proofolio_llm.config import ConfigError, LLMConfig, ModelRole
from proofolio_llm.errors import LLMTransientError
from proofolio_llm.schema import bundle_schema, complexity, to_api_schema
from proofolio_worker.errors import PermanentError

log = logging.getLogger("proofolio_llm")

CACHE_READ_FACTOR = 0.1  # cache reads cost 10 % of the input price
CACHE_WRITE_FACTOR = 1.25  # 5-minute cache writes cost 125 %


# Words with which the API says the DOCUMENT is the problem (unreadable or encrypted PDF, too many
# pages). Any other HTTP 400 is our own request being wrong (schema, parameter, retired model).
_DOCUMENT_WORDS = (
    "pdf",
    "document",
    "password",
    "encrypted",
    "corrupt",
    "too many pages",
    "page limit",
)
_REQUEST_WORDS = ("schema", "output_config", "parameter", "model", "max_tokens", "tool", "format")


def _error_text(exc: Exception) -> str:
    return str(getattr(exc, "message", "") or "").lower()


def classify(exc: Exception) -> tuple[bool, ErrorCode]:
    """(transient?, enum code) for a provider error. Implements the table in contracts/README.md."""
    if isinstance(exc, anthropic.APIStatusError):
        status = exc.status_code
        if status == 429:
            return True, ErrorCode.EXTERNAL_RATE_LIMITED
        if status >= 500 or status in (408, 409):
            return True, ErrorCode.AI_PROVIDER_UNAVAILABLE
        if status == 413:  # content too large
            return False, ErrorCode.SOURCE_UNREADABLE
        if status == 400:
            text = _error_text(exc)
            if any(w in text for w in _DOCUMENT_WORDS) and not any(
                w in text for w in _REQUEST_WORDS
            ):
                return False, ErrorCode.SOURCE_UNREADABLE
            return False, ErrorCode.INTERNAL_ERROR  # our request is wrong: a deployment bug
        return False, ErrorCode.INTERNAL_ERROR  # bad key, permission, not found: our bug
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return True, ErrorCode.AI_PROVIDER_UNAVAILABLE
    return False, ErrorCode.INTERNAL_ERROR


def _describe(exc: Exception) -> str:
    """Error name, HTTP status and the API's own message (no prompt or CV in it)."""
    parts = [type(exc).__name__]
    if isinstance(exc, anthropic.APIStatusError):
        parts.append(f"HTTP {exc.status_code}")
        body = exc.body
        error = body.get("error") if isinstance(body, dict) else None
        if isinstance(error, dict) and error.get("type"):
            parts.append(str(error["type"]))
        message = _error_text(exc)
        if message:
            parts.append(message[:200])
    return " ".join(parts)


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    raw = response.headers.get("retry-after") if response is not None else None
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def _content_blocks(prompt: str, documents: Sequence[Document] | None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for doc in documents or ():
        if doc.media_type == "application/pdf":
            source = {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(doc.data).decode("ascii"),
            }
        elif doc.media_type == "text/plain":
            source = {
                "type": "text",
                "media_type": "text/plain",
                "data": doc.data.decode("utf-8", errors="replace"),
            }
        else:
            raise PermanentError(
                ErrorCode.SOURCE_UNREADABLE,
                f"unsupported document type {doc.media_type!r} (PDF or plain text only)",
            )
        block: dict[str, Any] = {"type": "document", "source": source}
        if doc.name:
            block["title"] = doc.name
        blocks.append(block)
    blocks.append({"type": "text", "text": prompt})
    return blocks


def _retry_hint(reason: str) -> dict[str, Any]:
    """Extra text block for a retry. ``reason`` comes from ``SchemaViolation``: it names schema
    paths and keywords only, never values from the answer."""
    return {
        "type": "text",
        "text": (
            f"Your previous answer was rejected: {reason}. Answer again with ONE complete JSON "
            "object that fixes this."
        ),
    }


class _SchemaRejected(Exception):
    """HTTP 400 that blames the structured-output schema. Handled inside ``generate_json``."""


def _prompt_with_schema(prompt: str, api_schema: dict[str, Any]) -> str:
    return (
        f"{prompt}\n\nAnswer with ONE JSON object and nothing else (no markdown, no "
        "explanation) that matches this JSON Schema:\n"
        f"{json.dumps(api_schema, separators=(',', ':'))}"
    )


class AnthropicLLMClient:
    def __init__(
        self,
        config: LLMConfig,
        sdk_client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        if sdk_client is None:
            if not config.api_key:
                raise ConfigError(
                    "ANTHROPIC_API_KEY is not set (use LLM_PROVIDER=fake without a key)"
                )
            # max_retries=0: this class is the ONE retry layer (Failure Handling Design §4.1).
            sdk_client = anthropic.Anthropic(
                api_key=config.api_key, max_retries=0, timeout=config.timeout_seconds
            )
        self._sdk = sdk_client
        self._cfg = config
        self._sleep = sleep
        self._rejected: set[str] = set()  # API schemas the API refused: skip structured output
        self._rng = rng or random.Random()

    # -- public ---------------------------------------------------------------------------------

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        documents: Sequence[Document] | None = None,
        model_role: ModelRole = "extraction",
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        cfg = self._cfg
        full = bundle_schema(schema, cfg.contracts_dir)
        validator = Draft202012Validator(full)
        api_schema = to_api_schema(full)
        optional, unions = complexity(api_schema)
        structured = optional <= cfg.schema_max_optional and unions <= cfg.schema_max_union
        if not structured:
            # The API would answer HTTP 400 "schema too complex". Put the schema in the prompt
            # instead: our own validation and output retries still guarantee the result.
            log.info(
                "schema too complex for structured output (optional=%d max=%d, unions=%d max=%d): "
                "schema sent in the prompt",
                optional, cfg.schema_max_optional, unions, cfg.schema_max_union,
            )  # fmt: skip
        schema_key = json.dumps(api_schema, sort_keys=True)
        use_api_schema = structured and schema_key not in self._rejected
        content = _content_blocks(
            prompt if use_api_schema else _prompt_with_schema(prompt, api_schema), documents
        )
        total = 1 + cfg.output_retries
        reason = ""
        for attempt in range(1, total + 1):
            # A retry tells the model what was wrong (paths and keywords only, no CV values).
            sent = content + [_retry_hint(reason)] if reason else content
            try:
                text = self._call(
                    model_role, system, sent, api_schema if use_api_schema else None, attempt
                )
            except _SchemaRejected:
                # The API refused the schema for a reason the published limits do not cover
                # (for example its grammar-size limit). Retry once with the prompt fallback.
                log.warning(
                    "API rejected the schema (HTTP 400): retrying with the schema in the prompt"
                )
                use_api_schema = False
                self._rejected.add(schema_key)  # do not waste a call on it again
                content = _content_blocks(_prompt_with_schema(prompt, api_schema), documents)
                sent = content + [_retry_hint(reason)] if reason else content
                text = self._call(model_role, system, sent, None, attempt)
            try:
                return parse_and_validate(text, validator)
            except SchemaViolation as bad:
                reason = bad.reason
                log.warning(
                    "llm output invalid role=%s attempt=%d/%d: %s",
                    model_role,
                    attempt,
                    total,
                    reason,
                )
        raise output_invalid(reason, total)

    # -- one model call, with in-process retries for transient errors ---------------------------

    def _call(
        self,
        role: ModelRole,
        system: str | None,
        content: list[dict[str, Any]],
        api_schema: dict[str, Any] | None,
        output_attempt: int,
    ) -> str:
        cfg = self._cfg
        model = cfg.model_for(role)
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": cfg.max_tokens,
            "messages": [{"role": "user", "content": content}],
            "timeout": cfg.timeout_for(role),
        }
        if api_schema is not None:
            request["output_config"] = {"format": {"type": "json_schema", "schema": api_schema}}
        if system:
            request["system"] = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
        for attempt in range(1, cfg.max_attempts + 1):
            started = time.monotonic()
            try:
                response = self._sdk.messages.create(**request)
            except Exception as exc:  # noqa: BLE001 - classified right below
                transient, code = classify(exc)
                detail = _describe(exc)
                if (
                    api_schema is not None
                    and isinstance(exc, anthropic.APIStatusError)
                    and exc.status_code == 400
                    and any(w in _error_text(exc) for w in ("schema", "output_config", "compil"))
                ):
                    raise _SchemaRejected from None
                if not transient:
                    log.warning("llm request rejected role=%s: %s", role, detail)
                    raise PermanentError(code, f"LLM request rejected: {detail}") from None
                if attempt >= cfg.max_attempts:
                    raise LLMTransientError(
                        code, f"{detail} persisted after {attempt} attempt(s)"
                    ) from None
                delay = self._delay(attempt, _retry_after(exc))
                log.warning(
                    "llm transient error role=%s %s attempt=%d/%d, retrying in %.1fs",
                    role, type(exc).__name__, attempt, cfg.max_attempts, delay,
                )  # fmt: skip
                self._sleep(delay)
                continue
            self._log_usage(
                role, model, response, time.monotonic() - started, attempt, output_attempt
            )
            if response.stop_reason == "max_tokens":
                # The same request would be cut off again, so do not pay for retries.
                raise PermanentError(
                    ErrorCode.AI_OUTPUT_INVALID,
                    f"answer cut off at max_tokens={cfg.max_tokens} (raise LLM_MAX_TOKENS)",
                )
            if response.stop_reason == "refusal":
                return ""  # not valid JSON: counts as an invalid answer, retried
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")
        raise AssertionError("unreachable")  # pragma: no cover

    def _delay(self, attempt: int, retry_after: float | None) -> float:
        cfg = self._cfg
        base = cfg.backoff_base_seconds * cfg.backoff_factor ** (attempt - 1)
        delay = min(
            cfg.backoff_cap_seconds, base * (1 + self._rng.uniform(-cfg.jitter, cfg.jitter))
        )
        if retry_after is not None:
            delay = max(delay, min(retry_after, cfg.retry_after_max_seconds))
        return max(0.0, delay)

    def _log_usage(
        self,
        role: ModelRole,
        model: str,
        response: Any,
        seconds: float,
        attempt: int,
        out_attempt: int,
    ) -> None:
        u = response.usage
        inp = u.input_tokens or 0
        out = u.output_tokens or 0
        c_read = getattr(u, "cache_read_input_tokens", 0) or 0
        c_write = getattr(u, "cache_creation_input_tokens", 0) or 0
        price = self._cfg.price_for(role)
        cost = (
            inp * price.input_per_mtok
            + c_read * price.input_per_mtok * CACHE_READ_FACTOR
            + c_write * price.input_per_mtok * CACHE_WRITE_FACTOR
            + out * price.output_per_mtok
        ) / 1_000_000
        # Counts and cost only. Never the prompt, the document or the answer.
        log.info(
            "llm call ok role=%s model=%s input_tokens=%d output_tokens=%d "
            "cache_read_tokens=%d cache_write_tokens=%d est_cost_usd=%.6f latency_ms=%d "
            "call_attempt=%d output_attempt=%d stop_reason=%s",
            role, model, inp, out, c_read, c_write, cost, int(seconds * 1000), attempt, out_attempt,
            response.stop_reason,
        )  # fmt: skip
