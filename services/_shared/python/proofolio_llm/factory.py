"""Pick the client from the environment: ``LLM_PROVIDER=anthropic`` (default) or ``fake``."""

from __future__ import annotations

from collections.abc import Mapping

from proofolio_llm.anthropic_client import AnthropicLLMClient
from proofolio_llm.client import LLMClient
from proofolio_llm.config import LLMConfig
from proofolio_llm.fake import FixtureLLMClient


def create_llm_client(
    config: LLMConfig | None = None, env: Mapping[str, str] | None = None
) -> LLMClient:
    cfg = config or LLMConfig.from_env(env)
    if cfg.provider == "fake":
        return FixtureLLMClient(cfg)
    return AnthropicLLMClient(cfg)
