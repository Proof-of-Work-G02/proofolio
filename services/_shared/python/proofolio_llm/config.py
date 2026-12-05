"""LLM settings, all from environment variables (names match ``.env.example``).

Every number that controls retries, timeouts and cost lives here, not in the code
(AI-9; defaults come from Failure Handling Design §4.1 and §5).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

ModelRole = Literal["extraction", "generation"]
Provider = Literal["anthropic", "fake"]


class ConfigError(ValueError):
    """A setting is missing or invalid. A deployment mistake, not a runtime failure."""


@dataclass(frozen=True)
class ModelPrice:
    """Estimated USD per million tokens. Only used to log an estimated cost per call."""

    input_per_mtok: float
    output_per_mtok: float


@dataclass(frozen=True)
class LLMConfig:
    provider: Provider = "anthropic"
    api_key: str | None = None
    model_extraction: str = "claude-haiku-5-5"
    model_generation: str = "claude-sonnet-5-5"
    timeout_seconds: float = 60.0  # per call; extraction
    timeout_generation_seconds: float = 180.0  # per call; website generation writes much more
    max_tokens: int = 16000
    # Transient errors (429, 5xx, timeout, connection): total attempts per model call.
    max_attempts: int = 3
    backoff_base_seconds: float = 1.0
    backoff_factor: float = 2.0
    backoff_cap_seconds: float = 15.0
    jitter: float = 0.25  # +-25 %
    retry_after_max_seconds: float = 60.0  # longest Retry-After we are willing to wait in-process
    # Extra model calls when the answer fails schema validation (then AI_OUTPUT_INVALID).
    output_retries: int = 2
    price_extraction: ModelPrice = ModelPrice(0.10, 0.50)
    price_generation: ModelPrice = ModelPrice(2.0, 10.0)
    # The API refuses structured-output schemas above these limits (HTTP 400). Over the limit we
    # send no schema to the API, put it in the prompt instead, and rely on our own validation.
    schema_max_optional: int = 24
    schema_max_union: int = 16
    contracts_dir: str | None = None
    fake_fixtures_dir: str | None = None

    def model_for(self, role: ModelRole) -> str:
        if role == "extraction":
            return self.model_extraction
        if role == "generation":
            return self.model_generation
        raise ValueError(f"unknown model_role {role!r}")

    def timeout_for(self, role: ModelRole) -> float:
        return self.timeout_seconds if role == "extraction" else self.timeout_generation_seconds

    def price_for(self, role: ModelRole) -> ModelPrice:
        return self.price_extraction if role == "extraction" else self.price_generation

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LLMConfig:
        e = os.environ if env is None else env
        d = cls()

        def num(name: str, default: float) -> float:
            raw = e.get(name, "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError:
                raise ConfigError(f"{name} must be a number, got {raw!r}") from None

        provider = e.get("LLM_PROVIDER", "").strip().lower() or d.provider
        if provider not in ("anthropic", "fake"):
            raise ConfigError(f"LLM_PROVIDER must be 'anthropic' or 'fake', got {provider!r}")
        cfg = cls(
            provider=provider,  # type: ignore[arg-type]
            api_key=e.get("ANTHROPIC_API_KEY", "").strip() or None,
            model_extraction=e.get("LLM_MODEL_EXTRACTION", "").strip() or d.model_extraction,
            model_generation=e.get("LLM_MODEL_GENERATION", "").strip() or d.model_generation,
            timeout_seconds=num("LLM_TIMEOUT_SECONDS", d.timeout_seconds),
            timeout_generation_seconds=num(
                "LLM_TIMEOUT_GENERATION_SECONDS", d.timeout_generation_seconds
            ),
            schema_max_optional=int(num("LLM_SCHEMA_MAX_OPTIONAL", d.schema_max_optional)),
            schema_max_union=int(num("LLM_SCHEMA_MAX_UNION", d.schema_max_union)),
            max_tokens=int(num("LLM_MAX_TOKENS", d.max_tokens)),
            max_attempts=int(num("LLM_MAX_ATTEMPTS", d.max_attempts)),
            backoff_base_seconds=num("LLM_BACKOFF_BASE_SECONDS", d.backoff_base_seconds),
            backoff_factor=num("LLM_BACKOFF_FACTOR", d.backoff_factor),
            backoff_cap_seconds=num("LLM_BACKOFF_CAP_SECONDS", d.backoff_cap_seconds),
            jitter=num("LLM_BACKOFF_JITTER", d.jitter),
            retry_after_max_seconds=num("LLM_RETRY_AFTER_MAX_SECONDS", d.retry_after_max_seconds),
            output_retries=int(num("LLM_OUTPUT_RETRIES", d.output_retries)),
            price_extraction=ModelPrice(
                num("LLM_PRICE_EXTRACTION_INPUT_PER_MTOK", d.price_extraction.input_per_mtok),
                num("LLM_PRICE_EXTRACTION_OUTPUT_PER_MTOK", d.price_extraction.output_per_mtok),
            ),
            price_generation=ModelPrice(
                num("LLM_PRICE_GENERATION_INPUT_PER_MTOK", d.price_generation.input_per_mtok),
                num("LLM_PRICE_GENERATION_OUTPUT_PER_MTOK", d.price_generation.output_per_mtok),
            ),
            contracts_dir=e.get("CONTRACTS_DIR", "").strip() or None,
            fake_fixtures_dir=e.get("LLM_FAKE_FIXTURES_DIR", "").strip() or None,
        )
        if (
            cfg.max_attempts < 1
            or cfg.output_retries < 0
            or min(cfg.timeout_seconds, cfg.timeout_generation_seconds) <= 0
        ):
            raise ConfigError(
                "LLM_MAX_ATTEMPTS >= 1, LLM_OUTPUT_RETRIES >= 0, LLM_TIMEOUT_SECONDS > 0"
            )
        return cfg

    def __repr__(self) -> str:  # never print the key
        return f"LLMConfig(provider={self.provider!r}, api_key={'set' if self.api_key else None})"
