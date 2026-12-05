"""Shared LLM client (AI-9): one small wrapper around the Claude API that returns validated JSON.

from proofolio_llm import create_llm_client, load_schema

llm = create_llm_client()                       # LLM_PROVIDER=fake -> no key needed
data = llm.generate_json(prompt, load_schema("extraction/cv-result"),
                         documents=[Document(pdf_bytes)], model_role="extraction")
"""

from proofolio_llm.anthropic_client import AnthropicLLMClient
from proofolio_llm.client import Document, LLMClient
from proofolio_llm.config import ConfigError, LLMConfig, ModelPrice, ModelRole
from proofolio_llm.errors import LLMTransientError
from proofolio_llm.factory import create_llm_client
from proofolio_llm.fake import Call, FakeLLMClient, FixtureLLMClient
from proofolio_llm.schema import bundle_schema, find_contracts_dir, load_schema, to_api_schema

__all__ = [
    "AnthropicLLMClient",
    "Call",
    "ConfigError",
    "Document",
    "FakeLLMClient",
    "FixtureLLMClient",
    "LLMClient",
    "LLMConfig",
    "LLMTransientError",
    "ModelPrice",
    "ModelRole",
    "bundle_schema",
    "create_llm_client",
    "find_contracts_dir",
    "load_schema",
    "to_api_schema",
]
