"""proofolio_llm (AI-9): retries, error mapping, validation, config, logging. No network, no key."""

from __future__ import annotations

import json
import logging
import random
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest

from proofolio_contracts.models import ErrorCode
from proofolio_llm import (
    AnthropicLLMClient,
    ConfigError,
    Document,
    FakeLLMClient,
    FixtureLLMClient,
    LLMConfig,
    LLMTransientError,
    bundle_schema,
    create_llm_client,
    load_schema,
    to_api_schema,
)
from proofolio_worker.errors import PermanentError, TransientError

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"name": {"type": "string", "minLength": 2}, "n": {"type": "integer"}},
    "required": ["name"],
    "additionalProperties": False,
}
GOOD = json.dumps({"name": "Alex", "n": 1})
SECRET_PROMPT = "PROMPT-WITH-PERSONAL-DATA-Alex-Popescu"


def status_error(
    status: int, headers: dict[str, str] | None = None, message: str = "boom"
) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, headers=headers or {}, request=request)
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    return anthropic.APIStatusError(message, response=response, body=body)


def response(text: str, stop: str = "end_turn") -> Any:
    usage = SimpleNamespace(
        input_tokens=1000, output_tokens=200, cache_read_input_tokens=500,
        cache_creation_input_tokens=100,
    )  # fmt: skip
    block = SimpleNamespace(type="text", text=text)
    return SimpleNamespace(content=[block], usage=usage, stop_reason=stop)


class FakeSDK:
    """Stands in for ``anthropic.Anthropic``: ``messages.create`` plays back a script."""

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make(script: list[Any], **cfg: Any) -> tuple[AnthropicLLMClient, FakeSDK, list[float]]:
    sdk = FakeSDK(script)
    sleeps: list[float] = []
    config = LLMConfig(api_key="test-key", **cfg)
    return (
        AnthropicLLMClient(config, sdk_client=sdk, sleep=sleeps.append, rng=random.Random(1)),
        sdk,
        sleeps,
    )


# --- validation retries ----------------------------------------------------------------------


def test_valid_output_is_returned_first_try() -> None:
    client, sdk, _ = make([response(GOOD)])
    assert client.generate_json("p", SCHEMA) == {"name": "Alex", "n": 1}
    assert len(sdk.requests) == 1


def test_invalid_output_is_retried_twice_then_ai_output_invalid() -> None:
    client, sdk, _ = make([response('{"name": "A"}')] * 3)  # minLength 2 breaks
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    assert len(sdk.requests) == 3  # 1 + 2 extra


def test_invalid_then_valid_succeeds() -> None:
    client, sdk, _ = make([response("not json"), response(GOOD)])
    assert client.generate_json("p", SCHEMA)["name"] == "Alex"
    assert len(sdk.requests) == 2


def test_retry_tells_the_model_what_was_wrong_without_values() -> None:
    client, sdk, _ = make([response('{"name": "A", "n": 1}'), response(GOOD)])
    client.generate_json("p", SCHEMA)
    first, second = (r["messages"][0]["content"] for r in sdk.requests)
    assert [b["type"] for b in first] == ["text"]  # first request has no hint
    hint = second[-1]["text"]
    assert "rejected" in hint and "/name" in hint and "minLength" in hint
    assert '"A"' not in hint  # paths and keywords only, never values from the answer


def test_missing_field_is_named_in_the_retry_hint() -> None:
    client, sdk, _ = make([response('{"n": 1}'), response(GOOD)])
    client.generate_json("p", SCHEMA)
    assert "required: name" in sdk.requests[1]["messages"][0]["content"][-1]["text"]


def test_refusal_is_retried_like_invalid_output() -> None:
    client, sdk, _ = make([response(GOOD, "refusal"), response(GOOD)])
    assert client.generate_json("p", SCHEMA)["name"] == "Alex"
    assert len(sdk.requests) == 2


def test_cut_off_answer_fails_at_once_without_paid_retries() -> None:
    client, sdk, _ = make([response('{"name": "Al', "max_tokens"), response(GOOD)])
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    assert "LLM_MAX_TOKENS" in str(err.value)
    assert len(sdk.requests) == 1


def test_output_retries_come_from_config() -> None:
    client, sdk, _ = make([response("{}")] * 5, output_retries=4)
    with pytest.raises(PermanentError):
        client.generate_json("p", SCHEMA)
    assert len(sdk.requests) == 5


# --- transient vs permanent errors -----------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, ErrorCode.EXTERNAL_RATE_LIMITED),
        (500, ErrorCode.AI_PROVIDER_UNAVAILABLE),
        (529, ErrorCode.AI_PROVIDER_UNAVAILABLE),
    ],
)
def test_transient_status_retried_then_transient_error_with_code(
    status: int, code: ErrorCode
) -> None:
    client, sdk, sleeps = make([status_error(status)] * 3)
    with pytest.raises(LLMTransientError) as err:
        client.generate_json("p", SCHEMA)
    assert isinstance(err.value, TransientError)
    assert err.value.code is code
    assert len(sdk.requests) == 3
    assert len(sleeps) == 2  # no sleep after the last attempt


def test_timeout_and_connection_errors_are_transient() -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    client, sdk, _ = make([anthropic.APITimeoutError(request=request), response(GOOD)])
    assert client.generate_json("p", SCHEMA)["name"] == "Alex"
    assert len(sdk.requests) == 2


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, ErrorCode.INTERNAL_ERROR),  # our request is wrong, not the user's file
        (413, ErrorCode.SOURCE_UNREADABLE),
        (401, ErrorCode.INTERNAL_ERROR),
        (403, ErrorCode.INTERNAL_ERROR),
        (404, ErrorCode.INTERNAL_ERROR),
    ],
)
def test_permanent_errors_are_not_retried(status: int, code: ErrorCode) -> None:
    client, sdk, sleeps = make([status_error(status), response(GOOD)])
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert err.value.code is code
    assert len(sdk.requests) == 1
    assert sleeps == []


def test_400_about_the_document_is_source_unreadable_and_says_why() -> None:
    err_in = status_error(400, message="The PDF specified is password protected.")
    client, sdk, _ = make([err_in])
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE
    assert "HTTP 400" in str(err.value)
    assert "password protected" in str(err.value)


def test_400_about_the_schema_is_retried_once_with_the_schema_in_the_prompt() -> None:
    client, sdk, _ = make(
        [status_error(400, message="Schema is too complex for compilation"), response(GOOD)]
    )
    assert client.generate_json("p", SCHEMA)["name"] == "Alex"
    assert "output_config" in sdk.requests[0]
    assert "output_config" not in sdk.requests[1]
    assert "JSON Schema" in sdk.requests[1]["messages"][0]["content"][-1]["text"]


def test_rejected_schema_is_remembered_so_the_next_call_skips_the_400() -> None:
    schema_400 = status_error(400, message="Schema is too complex for compilation")
    client, sdk, _ = make([schema_400, response(GOOD), response(GOOD)])
    client.generate_json("p", SCHEMA)
    client.generate_json("p", SCHEMA)
    assert len(sdk.requests) == 3  # 400, retry, then the second call goes straight to the prompt
    assert "output_config" not in sdk.requests[2]


def test_schema_400_without_a_schema_is_internal_error_with_the_api_message() -> None:
    schema_400 = status_error(400, message="Schema is too complex for compilation")
    client, sdk, _ = make([schema_400, status_error(400, message="model not found")])
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert err.value.code is ErrorCode.INTERNAL_ERROR
    assert "model not found" in str(err.value)
    assert "invalid_request_error" in str(err.value)
    assert len(sdk.requests) == 2


def test_transient_then_success() -> None:
    client, _, sleeps = make([status_error(503), status_error(429), response(GOOD)])
    assert client.generate_json("p", SCHEMA)["name"] == "Alex"
    assert len(sleeps) == 2


# --- backoff ---------------------------------------------------------------------------------


def test_backoff_grows_by_factor_and_respects_cap_and_jitter() -> None:
    client, _, sleeps = make([status_error(500)] * 6, max_attempts=6, jitter=0.25)
    with pytest.raises(LLMTransientError):
        client.generate_json("p", SCHEMA)
    base = [1, 2, 4, 8, 15]  # 16 is capped to 15
    assert len(sleeps) == 5
    for got, want in zip(sleeps, base, strict=True):
        assert want * 0.75 <= got <= min(15, want * 1.25) + 1e-9
    assert max(sleeps) <= 15


def test_backoff_numbers_come_from_config() -> None:
    client, _, sleeps = make(
        [status_error(500)] * 3, jitter=0.0, backoff_base_seconds=0.5, backoff_factor=3.0
    )
    with pytest.raises(LLMTransientError):
        client.generate_json("p", SCHEMA)
    assert sleeps == [0.5, 1.5]


def test_retry_after_is_honored_but_bounded() -> None:
    client, _, sleeps = make(
        [
            status_error(429, {"retry-after": "7"}),
            status_error(429, {"retry-after": "9999"}),
            response(GOOD),
        ],
        jitter=0.0,
        retry_after_max_seconds=30,
    )
    client.generate_json("p", SCHEMA)
    assert sleeps == [7.0, 30.0]


def test_max_attempts_from_config() -> None:
    client, sdk, _ = make([status_error(500)] * 5, max_attempts=5)
    with pytest.raises(LLMTransientError):
        client.generate_json("p", SCHEMA)
    assert len(sdk.requests) == 5


# --- the request we send ---------------------------------------------------------------------


def test_request_shape_model_pdf_cache_schema_timeout() -> None:
    client, sdk, _ = make([response(GOOD)], timeout_seconds=42.0, timeout_generation_seconds=99.0)
    client.generate_json(
        "extract",
        SCHEMA,
        [Document(b"%PDF-1.4 x", name="cv.pdf")],
        "generation",
        system="LONG SYSTEM",
    )
    req = sdk.requests[0]
    assert req["model"] == "claude-sonnet-5-5"
    assert req["timeout"] == 99.0  # generation has its own timeout
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    blocks = req["messages"][0]["content"]
    assert blocks[0]["type"] == "document"
    assert blocks[0]["source"]["media_type"] == "application/pdf"
    assert blocks[-1] == {"type": "text", "text": "extract"}
    fmt = req["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert '"minLength"' not in json.dumps(fmt["schema"])  # API does not accept it
    assert fmt["schema"]["additionalProperties"] is False


def test_extraction_role_uses_the_extraction_timeout() -> None:
    client, sdk, _ = make([response(GOOD)], timeout_seconds=42.0)
    client.generate_json("p", SCHEMA)
    assert sdk.requests[0]["timeout"] == 42.0


def test_extraction_role_uses_extraction_model_from_config() -> None:
    client, sdk, _ = make([response(GOOD)], model_extraction="my-haiku")
    client.generate_json("p", SCHEMA)
    assert sdk.requests[0]["model"] == "my-haiku"


def test_unsupported_document_type_is_permanent() -> None:
    client, sdk, _ = make([response(GOOD)])
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA, [Document(b"x", "application/zip")])
    assert err.value.code is ErrorCode.SOURCE_UNREADABLE
    assert sdk.requests == []


# --- secrets and logging ---------------------------------------------------------------------


def test_no_prompt_document_or_answer_in_logs_and_usage_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    answer = json.dumps({"name": "Alex-Secret-Answer", "n": 1})
    client, _, _ = make([response(answer)])
    client.generate_json(
        SECRET_PROMPT, SCHEMA, [Document(b"%PDF-SECRET-DOC")], system="SECRET-SYSTEM"
    )
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (SECRET_PROMPT, "SECRET-DOC", "Secret-Answer", "SECRET-SYSTEM", "test-key"):
        assert secret not in text
    assert "input_tokens=1000" in text
    assert "est_cost_usd=" in text
    assert all(r.levelno <= logging.INFO for r in caplog.records)


def test_invalid_output_log_has_no_values(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client, _, _ = make([response('{"name": "X", "secret": "X-PRIVATE"}')] * 3)
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", SCHEMA)
    assert "X-PRIVATE" not in "\n".join(r.getMessage() for r in caplog.records)
    assert "X-PRIVATE" not in str(err.value)


def test_api_key_comes_from_environment_only() -> None:
    cfg = LLMConfig.from_env({"ANTHROPIC_API_KEY": "sk-secret", "LLM_PROVIDER": "anthropic"})
    assert cfg.api_key == "sk-secret"
    assert "sk-secret" not in repr(cfg)
    with pytest.raises(ConfigError):
        create_llm_client(LLMConfig.from_env({"LLM_PROVIDER": "anthropic"}))


# --- config ----------------------------------------------------------------------------------


def test_config_defaults_match_failure_handling_design() -> None:
    c = LLMConfig.from_env({})
    assert (c.provider, c.timeout_seconds, c.max_attempts) == ("anthropic", 60.0, 3)
    assert (c.backoff_base_seconds, c.backoff_factor, c.backoff_cap_seconds) == (1.0, 2.0, 15.0)
    assert (c.jitter, c.output_retries) == (0.25, 2)
    assert (c.model_extraction, c.model_generation) == ("claude-haiku-5-5", "claude-sonnet-5-5")


def test_config_reads_env_and_rejects_bad_values() -> None:
    c = LLMConfig.from_env(
        {"LLM_MAX_ATTEMPTS": "5", "LLM_OUTPUT_RETRIES": "1", "LLM_MODEL_GENERATION": "m2"}
    )
    assert (c.max_attempts, c.output_retries, c.model_generation) == (5, 1, "m2")
    with pytest.raises(ConfigError):
        LLMConfig.from_env({"LLM_PROVIDER": "openai"})
    with pytest.raises(ConfigError):
        LLMConfig.from_env({"LLM_TIMEOUT_SECONDS": "soon"})


# --- schema handling -------------------------------------------------------------------------


def test_contract_schema_bundles_and_api_copy_is_closed() -> None:
    full = bundle_schema(load_schema("extraction/cv-result"))
    assert "$ref" not in json.dumps(full)
    api = to_api_schema(full)
    text = json.dumps(api)
    for banned in ('"$ref"', '"pattern"', '"minLength"', '"allOf"', '"if"', '"oneOf"', '"$defs"'):
        assert banned not in text


# --- fakes -----------------------------------------------------------------------------------


def test_fake_client_returns_queued_responses_and_records_calls() -> None:
    fake = FakeLLMClient([{"a": 1}, PermanentError(ErrorCode.AI_OUTPUT_INVALID, "x")])
    assert fake.generate_json("p1", SCHEMA, model_role="generation") == {"a": 1}
    with pytest.raises(PermanentError):
        fake.generate_json("p2", SCHEMA)
    assert [c.prompt for c in fake.calls] == ["p1", "p2"]
    assert fake.calls[0].model_role == "generation"
    with pytest.raises(AssertionError):
        fake.generate_json("p3", SCHEMA)


@pytest.mark.parametrize(
    "name",
    ["extraction/cv-result", "extraction/linkedin-result", "extraction/github-result",
     "website/website-draft", "profile/unified-profile"],
)  # fmt: skip
def test_fixture_client_returns_valid_example_for_each_contract(name: str) -> None:
    out = FixtureLLMClient().generate_json("anything", load_schema(name))
    assert out["schemaVersion"] == 1
    assert out == FixtureLLMClient().generate_json("again", load_schema(name))  # deterministic


def test_llm_provider_fake_needs_no_key() -> None:
    client = create_llm_client(env={"LLM_PROVIDER": "fake"})
    assert isinstance(client, FixtureLLMClient)
    assert client.generate_json("p", load_schema("extraction/cv-result"))["schemaVersion"] == 1


def test_fixture_client_without_schema_id_is_a_clear_permanent_error() -> None:
    with pytest.raises(PermanentError) as err:
        FixtureLLMClient().generate_json("p", SCHEMA)
    assert err.value.code is ErrorCode.INTERNAL_ERROR


# --- API complexity limits (structured outputs: 24 optional properties, 16 unions) -----------


def test_real_contract_schemas_are_checked_against_the_api_limits() -> None:
    """Which contract schemas can use structured output as they are today."""
    from proofolio_llm.schema import complexity

    def stats(name: str) -> tuple[int, int]:
        return complexity(to_api_schema(bundle_schema(load_schema(name))))

    assert stats("extraction/github-result")[0] <= 24
    assert stats("extraction/cv-result")[0] > 24  # too complex: falls back to the prompt
    assert stats("extraction/linkedin-result")[0] > 24


def test_complex_schema_is_sent_in_the_prompt_not_to_the_api() -> None:
    schema = load_schema("extraction/cv-result")
    example = FixtureLLMClient().generate_json("x", schema)
    client, sdk, _ = make([response("```json\n" + json.dumps(example) + "\n```")])
    assert client.generate_json("Extract the CV", schema)["schemaVersion"] == 1
    req = sdk.requests[0]
    assert "output_config" not in req  # the API would answer HTTP 400
    prompt = req["messages"][0]["content"][-1]["text"]
    assert prompt.startswith("Extract the CV")
    assert '"additionalProperties":false' in prompt  # the (simplified) schema is in the prompt


def test_simple_schema_still_uses_structured_output() -> None:
    client, sdk, _ = make([response(GOOD)])
    client.generate_json("p", SCHEMA)
    assert "output_config" in sdk.requests[0]


def test_complex_schema_answer_is_still_validated_and_retried() -> None:
    schema = load_schema("extraction/cv-result")
    client, sdk, _ = make([response('{"schemaVersion": 1}')] * 3)
    with pytest.raises(PermanentError) as err:
        client.generate_json("p", schema)
    assert err.value.code is ErrorCode.AI_OUTPUT_INVALID
    assert len(sdk.requests) == 3


def test_api_schema_keeps_supported_formats_only() -> None:
    api = to_api_schema(
        {
            "type": "object",
            "properties": {
                "when": {"type": "string", "format": "date-time"},
                "odd": {"type": "string", "format": "x-custom"},
            },
        }
    )
    assert api["properties"]["when"]["format"] == "date-time"
    assert "format" not in api["properties"]["odd"]
    assert "format=x-custom" in api["properties"]["odd"]["description"]


def test_missing_required_fields_are_named_in_the_error() -> None:
    from jsonschema import Draft202012Validator

    from proofolio_llm.client import SchemaViolation, parse_and_validate

    validator = Draft202012Validator(
        {"type": "object", "required": ["a", "b", "c"], "properties": {"d": {"type": "string"}}}
    )
    with pytest.raises(SchemaViolation) as info:
        parse_and_validate('{"b": 1}', validator)
    assert "required: a" in info.value.reason and "required: c" in info.value.reason
    assert "required: b" not in info.value.reason
    with pytest.raises(SchemaViolation) as info:
        parse_and_validate('{"a": 1, "b": 1, "c": 1, "d": 5}', validator)
    assert info.value.reason.endswith("(type)")
