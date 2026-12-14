"""Exercise the evaluator itself, including negative cases and the quality gate."""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from proofolio_contracts.models import ErrorCode
from proofolio_llm import FakeLLMClient, LLMConfig
from proofolio_worker import PermanentError, TransientError

from scripts.evaluation.metrics import compare, unsupported_count
from scripts.evaluation.recordings import Replay
from scripts.evaluation.runner import (
    FIXTURES,
    ROOT,
    UsageCapture,
    main,
    profile_reference,
    read_json,
    run_case,
)
from scripts.evaluation.safety import github_evidence_problems

CONFIG = LLMConfig(provider="fake")


@pytest.fixture(autouse=True)
def contract_location(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTRACTS_DIR", str(ROOT / "contracts"))


def fixture(service: str, prefix: str) -> dict[str, Any]:
    return next(
        c
        for c in read_json(FIXTURES / "manifest.json")[service]
        if c["id"].startswith(prefix)
    )


def website_case() -> dict[str, Any]:
    paths = read_json(FIXTURES / "manifest.json")["profiles"]
    return {
        "id": "website-unified-classic",
        "outcome": "SUCCESS",
        "input": paths["unifiedProfile"],
        "expected": paths["websiteDraft"],
    }


def test_all_fixtures_and_json_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even if the shell has selected the real provider, the default command is offline.
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = tmp_path / "report.json"
    assert main(["--output", str(path)]) == 0
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["provider"] == "fake"
    manifest = read_json(FIXTURES / "manifest.json")
    case_count = sum(len(manifest[key]) for key in ("cv", "linkedin", "github")) + 1
    assert report["summary"]["cases"] == case_count
    assert report["summary"]["outcomes_matched"] == case_count
    assert report["summary"]["schema_valid_rate"] == 1
    assert report["summary"]["reported_cost_usd"] == 0
    assert report["summary"]["micro_f1"] >= 0.85
    assert report["passed"]
    assert len(report["services"]) == 4
    assert all(r["usage"]["input_tokens"] == 0 for r in report["cases"])
    assert all(r["unsupported_facts"] in (None, 0) for r in report["cases"])
    # Reports are metrics only; no document/profile values or secret fields.
    text = path.read_text(encoding="utf-8")
    assert "alex@example.com" not in text
    assert "ANTHROPIC_API_KEY" not in text


def test_gate_fails_and_still_writes_artifact(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    assert main(["--output", str(path), "--min-f1", "1"]) == 1
    result = read_json(path)
    assert not result["passed"]
    assert any("overall_f1_below_threshold" in f["reasons"] for f in result["failures"])


def test_invented_cv_skill_is_not_supported() -> None:
    case = fixture("cv", "cv-05")
    profile = read_json(FIXTURES / case["expected"])["profile"]
    profile["skills"].append("Quantum Surgery")
    row = run_case("cv", case, CONFIG, llm=FakeLLMClient([profile]))
    assert row.schema_valid
    assert row.unsupported_facts == 1
    assert row.source_unconfirmed_facts == 1
    assert row.score is not None and row.score.fp == 1


def test_invalid_cv_schema_is_not_credited() -> None:
    row = run_case(
        "cv", fixture("cv", "cv-01"), CONFIG, llm=FakeLLMClient([{"fullName": 42}])
    )
    assert not row.outcome_matches
    assert row.error_code == "AI_OUTPUT_INVALID"
    assert row.invalid_model_answers == 1


def test_non_linkedin_requires_classifier_not_provider_error() -> None:
    case = fixture("linkedin", "linkedin-03")
    ok = run_case("linkedin", case, CONFIG)
    assert ok.outcome_matches and ok.error_code == "SOURCE_UNREADABLE"
    row = run_case(
        "linkedin",
        case,
        CONFIG,
        llm=FakeLLMClient([PermanentError(ErrorCode.SOURCE_UNREADABLE)]),
    )
    assert not row.outcome_matches


def test_linkedin_unsupported_golden_metadata_is_not_rewarded() -> None:
    case = fixture("linkedin", "linkedin-01")
    expected = read_json(FIXTURES / case["expected"])
    reference = profile_reference(case, expected)
    assert unsupported_count(reference, expected["profile"]) == 2
    row = run_case("linkedin", case, CONFIG, llm=FakeLLMClient([expected["profile"]]))
    assert row.unsupported_facts == 2
    assert row.source_unconfirmed_facts == 2


def test_swapping_dates_between_jobs_is_not_supported() -> None:
    source = {
        "workExperience": [
            {"company": "A", "position": "Dev", "startDate": "2020"},
            {"company": "B", "position": "Dev", "startDate": "2024"},
        ]
    }
    actual = copy.deepcopy(source)
    actual["workExperience"][0]["startDate"] = "2024"
    actual["workExperience"][1]["startDate"] = "2020"
    assert unsupported_count(source, actual) == 2
    assert compare(source, actual).f1 < 1
    assert (
        unsupported_count(
            source, {"workExperience": list(reversed(source["workExperience"]))}
        )
        == 0
    )


def test_prose_similarity_does_not_prove_truth() -> None:
    expected = {"summary": "The developer maintained the reporting service."}
    actual = {"summary": "The developer did not maintain the reporting service."}
    assert unsupported_count(expected, actual) == 1


def test_website_fallback_is_not_counted_as_model_success() -> None:
    row = run_case(
        "website",
        website_case(),
        CONFIG,
        llm=FakeLLMClient([TransientError("test provider failure")]),
    )
    assert row.schema_valid is True  # fallback works, as expected from AI-16
    assert row.model_errors == 1
    assert row.model_answer_used is False


def test_invalid_website_model_answer_is_detected_before_fallback() -> None:
    row = run_case(
        "website",
        website_case(),
        CONFIG,
        llm=FakeLLMClient([{"schemaVersion": 1, "content": {"sections": []}}]),
    )
    assert row.schema_valid is True
    assert row.invalid_model_answers == 1
    assert row.model_answer_used is False


def test_fake_replay_rejects_unrecorded_requests() -> None:
    replay = Replay(FIXTURES, "github/recordings.json")
    with pytest.raises(AssertionError, match="Unrecorded"):
        replay("https://api.github.com/users/unknown-eval-example", {}, 1)


def test_github_wrong_file_evidence_is_detected() -> None:
    data = (
        Replay(FIXTURES, "github/recordings.json")
        .client()
        .fetch_user("alex-popescu-dev")
    )
    fabricated = [
        {
            "name": "portfolio-api",
            "technologies": [
                {
                    "name": "Kubernetes",
                    "certainty": "OBSERVED",
                    "evidence": [{"kind": "FILE_PATH", "path": "nonexistent.yaml"}],
                }
            ],
        }
    ]
    assert github_evidence_problems(data, fabricated) > 0


def test_token_usage_counts_all_reported_provider_responses() -> None:
    capture = UsageCapture()
    for _ in range(2):
        capture.emit(
            logging.LogRecord(
                "proofolio_llm",
                logging.INFO,
                "client.py",
                1,
                "llm call ok role=%s",
                (
                    "extraction",
                    "test-model",
                    100,
                    25,
                    4,
                    8,
                    0.000123,
                    10,
                    1,
                    1,
                    "end_turn",
                ),
                None,
            )
        )
    usage = capture.report(False, 1, 0)
    assert usage["input_tokens"] == 200 and usage["output_tokens"] == 50
    assert usage["cache_read_tokens"] == 8 and usage["cache_write_tokens"] == 16
    assert usage["provider_responses"] == 2
    assert usage["estimated_cost_usd"] == pytest.approx(0.000246)
    assert UsageCapture().report(False, 1, 1)["estimated_cost_usd"] is None


def test_real_provider_requires_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--provider", "anthropic", "--output", str(tmp_path / "no-report.json")])
    assert exc.value.code == 2
