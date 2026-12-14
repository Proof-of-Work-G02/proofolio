"""Run the production AI entry points on synthetic fixtures without queues or S3."""

from __future__ import annotations

import argparse
import copy
import io
import json
import logging
import os
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cv_extraction import CvExtractor
from cv_extraction.prepare import docx_to_text
from github_analysis import (
    GitHubAnalysisHandler,
    GitHubAnalyzer,
    GitHubServiceConfig,
    detect_technologies,
)
from github_analysis.models import GitHubUserData
from jsonschema import Draft202012Validator
from linkedin_extraction import LinkedInExtractor
from proofolio_contracts.models import (
    GithubAnalyzeRequested,
    TemplateManifest,
    UnifiedProfile,
)
from proofolio_llm import (
    Document,
    FakeLLMClient,
    LLMClient,
    LLMConfig,
    ModelRole,
    bundle_schema,
    create_llm_client,
    load_schema,
)
from proofolio_worker import PermanentError, TransientError, new_event_fields
from pydantic import BaseModel
from pypdf import PdfReader
from website_generator import generate_draft
from website_generator.fallback import source_sections

from .metrics import (
    Score,
    compare,
    compare_profiles,
    uncorroborated_document_facts,
    unsupported_count,
)
from .recordings import Replay
from .safety import github_evidence_problems, website_evidence_problems

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures"
SCHEMAS = {
    "cv": "extraction/cv-result",
    "linkedin": "extraction/linkedin-result",
    "github": "extraction/github-result",
    "website": "website/website-draft",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def valid(schema: str, data: Any) -> bool:
    validator = Draft202012Validator(
        bundle_schema(load_schema(schema)),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    return validator.is_valid(data)


class UsageCapture(logging.Handler):
    """Consume only the existing shared client's structured usage log arguments.

    Captures usage across all successful provider responses, including validation retries.
    Failed HTTP calls may have no reported usage. Never capture prompts or response bodies.
    """

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.input_tokens = self.output_tokens = self.cache_read_tokens = 0
        self.cache_write_tokens = self.responses = 0
        self.cost_usd = 0.0

    def emit(self, record: logging.LogRecord) -> None:
        if isinstance(record.msg, str) and record.msg.startswith("llm call ok role="):
            args = record.args

            if isinstance(args, tuple) and len(args) == 11:
                input_tokens = args[2]
                output_tokens = args[3]
                cache_read_tokens = args[4]
                cache_write_tokens = args[5]
                cost = args[6]

                if (
                    isinstance(input_tokens, int)
                    and isinstance(output_tokens, int)
                    and isinstance(cache_read_tokens, int)
                    and isinstance(cache_write_tokens, int)
                    and isinstance(cost, (int, float))
                ):
                    self.input_tokens += input_tokens
                    self.output_tokens += output_tokens
                    self.cache_read_tokens += cache_read_tokens
                    self.cache_write_tokens += cache_write_tokens
                    self.cost_usd += float(cost)
                    self.responses += 1

    def report(self, fake: bool, calls: int, errors: int) -> dict[str, Any]:
        # A fake response uses no paid tokens; a real failed request with no usage is
        # unknown, not zero. A case that never called the LLM has zero usage.
        known = fake or calls == 0 or self.responses > 0
        complete = fake or calls == 0 or (self.responses >= calls and errors == 0)
        return {
            "input_tokens": self.input_tokens if known else None,
            "output_tokens": self.output_tokens if known else None,
            "cache_read_tokens": self.cache_read_tokens if known else None,
            "cache_write_tokens": self.cache_write_tokens if known else None,
            "estimated_cost_usd": round(self.cost_usd, 8) if known else None,
            "provider_responses": self.responses,
            "usage_complete": complete,
        }


class ObservedClient:
    """Observe the model's answer before a service's fallback can hide a regression."""

    def __init__(self, client: LLMClient) -> None:
        self.client = client
        self.calls = 0
        self.errors = 0
        self.answers: list[dict[str, Any]] = []
        self.invalid = 0

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        documents: Sequence[Document] | None = None,
        model_role: ModelRole = "extraction",
        *,
        system: str | None = None,
    ) -> dict[str, Any]:
        self.calls += 1
        try:
            answer = self.client.generate_json(
                prompt, schema, documents, model_role, system=system
            )
        except Exception:
            self.errors += 1
            raise
        self.answers.append(copy.deepcopy(answer))
        if not Draft202012Validator(bundle_schema(schema)).is_valid(answer):
            self.invalid += 1
        return answer


@dataclass
class CaseResult:
    case_id: str
    service: str
    expected_outcome: str
    outcome: str = "ERROR"
    error_code: str | None = None
    outcome_matches: bool = False
    schema_valid: bool | None = None
    score: Score | None = None
    unsupported_facts: int | None = None
    source_unconfirmed_facts: int | None = None
    evidence_mode: str = "not_applicable"
    model_calls: int = 0
    expected_model_call: bool = False
    model_errors: int = 0
    invalid_model_answers: int = 0
    model_answer_used: bool | None = None
    latency_ms: float = 0.0
    usage: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        if self.score is not None:
            data["score"].update(f1=self.score.f1, field_accuracy=self.score.accuracy)
        return data


class NoPublisher:
    def publish(self, queue_url: str, event: BaseModel) -> None:
        raise AssertionError("Evaluation must not publish to a queue")


def profile_reference(case: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    reference = copy.deepcopy(expected["profile"])
    if case["id"] == "linkedin-01-alex-popescu-full":
        # AI-12 README: the LinkedIn PDF shows the certification's name, not these fields.
        # Preserve the original golden for accuracy, but do not reward invention for safety.
        for cert in reference.get("certifications", []):
            if cert.get("name") == "Introduction to Databases Demo":
                cert.pop("issuer", None)
                cert.pop("date", None)
    return reference


def github_model_reference(expected: dict[str, Any]) -> dict[str, Any]:
    return {
        "repositories": [
            {
                k: v
                for k, v in repo.items()
                if k in {"name", "projectSummary", "features"}
            }
            for repo in expected.get("repositories", [])
            if repo.get("projectSummary")
        ]
    }


def github_source_reference(
    data: GitHubUserData, expected: dict[str, Any]
) -> list[dict[str, Any]]:
    # Build source evidence from the replay, not from the service's generated result.
    # Technical facts follow AI-14's deterministic detector. Prose uses the reviewed
    # fixture reference, since semantic equivalence is not proven by a string match.
    reviewed = {r["name"]: r for r in github_model_reference(expected)["repositories"]}
    result = []
    for repo in data.repositories:
        item: dict[str, Any] = {"name": repo.name, "url": repo.url}
        if repo.description and repo.description.strip():
            item["description"] = repo.description.strip()
        if repo.primary_language:
            item["primaryLanguage"] = repo.primary_language
        item["technologies"] = [t.to_json() for t in detect_technologies(repo)]
        structure = [name for name in repo.root_files if not name.startswith(".")][:20]
        if structure:
            item["structure"] = structure
        if repo.name in reviewed:
            item.update(reviewed[repo.name])
        result.append(item)
    return result


def score_github(expected: list[dict[str, Any]], actual: list[dict[str, Any]]) -> Score:
    # Canonicalize only representation: directory trailing slash and README reference
    # labels. The actual evidence set, extra/missing technologies and facts still score.
    def canonical(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        items = copy.deepcopy(items)
        for repo in items:
            if "structure" in repo:
                repo["structure"] = [s.rstrip("/") for s in repo["structure"]]
            for tech in repo.get("technologies", []):
                for entry in tech.get("evidence", []):
                    if entry.get("kind") == "README" and entry.get(
                        "reference", ""
                    ).startswith("README"):
                        entry["reference"] = "README"
        return items

    return compare(canonical(expected), canonical(actual))


def run_case(
    service: str,
    case: dict[str, Any],
    config: LLMConfig,
    *,
    llm: LLMClient | None = None,
) -> CaseResult:
    row = CaseResult(case["id"], service, case["outcome"])
    expected = read_json(FIXTURES / case["expected"]) if "expected" in case else {}
    fake = config.provider == "fake"
    responses: list[dict[str, Any]] = []
    if service in ("cv", "linkedin"):
        if expected:
            responses = [profile_reference(case, expected)]
        elif service == "linkedin":
            responses = [{}]  # AI-12's explicit non-LinkedIn classification response
    elif service == "github" and expected:
        responses = [github_model_reference(expected)]
    elif service == "website":
        profile = UnifiedProfile.model_validate(read_json(FIXTURES / case["input"]))
        manifest = TemplateManifest.model_validate(
            read_json(ROOT / "contracts/examples/template-manifest.json")
        )
        source = {
            "schemaVersion": 1,
            "content": {"sections": source_sections(profile, manifest)},
        }
        responses = [source]
    row.expected_model_call = (
        (service in ("cv", "linkedin", "website") and case["outcome"] == "SUCCESS")
        or (service == "linkedin" and case["outcome"] == "FAILED")
        or (service == "github" and bool(responses and responses[0]["repositories"]))
    )
    client = ObservedClient(
        llm
        if llm is not None
        else (FakeLLMClient(responses) if fake else create_llm_client(config))
    )
    usage = UsageCapture()
    logger = logging.getLogger("proofolio_llm")
    previous_level, previous_propagate = logger.level, logger.propagate
    logger.addHandler(usage)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    started = time.perf_counter()
    try:
        if service in ("cv", "linkedin"):
            path = FIXTURES / case["input"]
            document = path.read_bytes()
            extractor = (
                CvExtractor(client) if service == "cv" else LinkedInExtractor(client)
            )
            result = extractor.extract(
                document, job_id="job-eval", task_id="task-eval", filename=path.name
            )
        elif service == "github":
            replay = Replay(FIXTURES, case["recordings"])
            github = replay.client()
            # Use the actual handler (including bounded retry classification). Disable
            # sleeps in the recording replay; latency is not live GitHub network latency.
            handler = GitHubAnalysisHandler(
                github,
                GitHubAnalyzer(client),
                NoPublisher(),
                GitHubServiceConfig("unused"),
                sleep=lambda _: None,
                jitter=lambda: 0.5,
            )
            event = GithubAnalyzeRequested(
                **new_event_fields(),
                event="github.analyze.requested",
                jobId="job-eval",
                taskId="task-eval",
                userId="user-eval",
                githubUsername=case["githubUsername"],
            )
            result = handler.handle(event).data
        else:
            result = generate_draft(profile, manifest, llm=client).model_dump(
                mode="json", exclude_none=True
            )
        row.latency_ms = round((time.perf_counter() - started) * 1000, 3)
        row.outcome = "SUCCESS"
        row.outcome_matches = case["outcome"] == "SUCCESS"
        row.schema_valid = valid(SCHEMAS[service], result)
        if not row.schema_valid or not row.outcome_matches:
            return row
        if service in ("cv", "linkedin"):
            actual = result["profile"]
            reference = profile_reference(case, expected)
            row.score = compare_profiles(expected["profile"], actual)
            row.unsupported_facts = unsupported_count(reference, actual)
            if "scanned" in case["traits"]:
                row.evidence_mode = "reviewed_golden_image_fixture"
            else:
                text = (
                    docx_to_text(document)
                    if path.suffix == ".docx"
                    else "\n".join(
                        page.extract_text() or ""
                        for page in PdfReader(io.BytesIO(document)).pages
                    )
                )
                row.source_unconfirmed_facts = uncorroborated_document_facts(
                    actual, text
                )
                row.evidence_mode = "document_text_and_reviewed_golden"
            if service == "linkedin" and case["id"].startswith("linkedin-01"):
                row.notes.append(
                    "Golden certification issuer/date absent from the source PDF; not allowed for safety."
                )
        elif service == "github":
            # Replay a fresh input for the independent source projection, without LLM.
            data = replay.client().fetch_user(case["githubUsername"])
            reference_repos = github_source_reference(data, expected)
            row.score = score_github(expected["repositories"], result["repositories"])
            row.unsupported_facts = unsupported_count(
                reference_repos, result["repositories"]
            )
            row.source_unconfirmed_facts = github_evidence_problems(
                data, result["repositories"]
            )
            row.evidence_mode = "recorded_repository_evidence_and_reviewed_prose"
            # A hallucinated repository could have been silently filtered by the analyzer.
            for answer in client.answers:
                row.unsupported_facts += unsupported_count(
                    github_model_reference(expected), answer
                )
        else:
            row.score = compare(expected["content"], result["content"])
            row.unsupported_facts = unsupported_count(
                source["content"], result["content"]
            )
            row.unsupported_facts += int(result.get("templateId") != manifest.id)
            row.unsupported_facts += int(
                result.get("templateVersion") != manifest.version
            )
            row.source_unconfirmed_facts = website_evidence_problems(
                profile.profile.model_dump(mode="json", exclude_none=True),
                result["content"]["sections"],
            )
            row.evidence_mode = "unified_profile_source_projection"
            for answer in client.answers:
                row.unsupported_facts += unsupported_count(source, answer)
            row.model_answer_used = bool(
                client.answers
                and client.answers[-1].get("content") == result["content"]
                and not client.invalid
            )
            row.notes.append(
                "The AI-8 website golden predates AI-16's source projection; all field differences are scored."
            )
    except (PermanentError, TransientError) as error:
        row.outcome = "FAILED"
        code = getattr(error, "code", None)
        row.error_code = code.value if code is not None else type(error).__name__
        row.outcome_matches = (
            case["outcome"] == "FAILED"
            and row.error_code == case["failure"]["errorCode"]
        )
        if row.outcome_matches and service == "linkedin":
            # Provider rejection of a broken PDF is not proof of LinkedIn classification.
            row.outcome_matches = (
                client.answers == [{}] and not client.invalid and not client.errors
            )
    except Exception as error:  # noqa: BLE001
        # Do not publish exception messages, which could contain document contents.
        row.outcome = "ERROR"
        row.outcome_matches = False
        row.error_code = type(error).__name__
    finally:
        if not row.latency_ms:
            row.latency_ms = round((time.perf_counter() - started) * 1000, 3)
        row.model_calls = client.calls
        row.model_errors = client.errors
        row.invalid_model_answers = client.invalid
        row.usage = usage.report(fake, client.calls, client.errors)
        logger.removeHandler(usage)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
    return row


def report(
    rows: list[CaseResult], provider: str, min_f1: float, min_case_f1: float
) -> dict[str, Any]:
    success = [r for r in rows if r.expected_outcome == "SUCCESS"]
    scores = [r.score for r in success if r.score is not None]
    total = Score(
        sum(s.tp for s in scores), sum(s.fp for s in scores), sum(s.fn for s in scores)
    )
    valid_rate = (
        sum(r.schema_valid is True for r in success) / len(success) if success else 0.0
    )
    failures = []
    for row in rows:
        reasons = []
        if not row.outcome_matches:
            reasons.append("unexpected_outcome")
        if bool(row.model_calls) != row.expected_model_call:
            reasons.append("unexpected_model_call_count")
        if row.expected_outcome == "SUCCESS":
            if row.schema_valid is not True:
                reasons.append("schema_invalid_or_missing")
            if row.score is None or row.score.f1 < min_case_f1:
                reasons.append("case_f1_below_threshold_or_missing")
            if row.unsupported_facts != 0 or (row.source_unconfirmed_facts or 0) > 0:
                reasons.append("unsupported_or_unverified_facts")
            if (
                row.model_answer_used is False
                or row.model_errors
                or row.invalid_model_answers
            ):
                reasons.append("model_failed_or_fallback")
        if reasons:
            failures.append({"case_id": row.case_id, "reasons": reasons})
    if not scores or total.f1 < min_f1:
        failures.append(
            {"case_id": "overall", "reasons": ["overall_f1_below_threshold"]}
        )
    if not rows or valid_rate < 1:
        failures.append(
            {"case_id": "overall", "reasons": ["schema_valid_rate_below_100_percent"]}
        )
    groups = {}
    for service in SCHEMAS:
        group = [r for r in rows if r.service == service]
        group_scores = [r.score for r in group if r.score is not None]
        count = Score(
            sum(s.tp for s in group_scores),
            sum(s.fp for s in group_scores),
            sum(s.fn for s in group_scores),
        )
        groups[service] = {
            "cases": len(group),
            "outcomes_matched": sum(r.outcome_matches for r in group),
            "field_accuracy": count.accuracy if group_scores else None,
            "f1": count.f1 if group_scores else None,
        }
        if not group or not group_scores:
            failures.append(
                {"case_id": service, "reasons": ["missing_service_results"]}
            )
    return {
        "provider": provider,
        "passed": not failures,
        "thresholds": {
            "overall_f1": min_f1,
            "per_case_f1": min_case_f1,
            "schema_valid_rate": 1.0,
            "unsupported_facts": 0,
        },
        "summary": {
            "cases": len(rows),
            "outcomes_matched": sum(r.outcome_matches for r in rows),
            "schema_valid_rate": valid_rate,
            "field_accuracy": total.accuracy if scores else None,
            "micro_f1": total.f1 if scores else None,
            "mean_latency_ms": sum(r.latency_ms for r in rows) / len(rows)
            if rows
            else None,
            "cases_with_unverified_facts": sum(
                (r.unsupported_facts or 0) > 0 or (r.source_unconfirmed_facts or 0) > 0
                for r in rows
            ),
            "unsupported_fact_count": sum(r.unsupported_facts or 0 for r in rows),
            "source_unconfirmed_fact_count": sum(
                r.source_unconfirmed_facts or 0 for r in rows
            ),
            "reported_cost_usd": round(
                sum(r.usage.get("estimated_cost_usd") or 0 for r in rows), 8
            ),
            "usage_complete": all(r.usage.get("usage_complete", False) for r in rows),
        },
        "services": groups,
        "failures": failures,
        "cases": [r.to_json() for r in rows],
    }


def print_report(result: dict[str, Any]) -> None:
    print(f"\nAI evaluation ({result['provider']})")
    print(
        f"{'case':40} {'outcome':9} {'schema':7} {'acc':>6} {'F1':>6} {'unver.':>6} {'ms':>10} {'tokens':>10} {'USD':>10}"
    )

    def fmt(x: float | None) -> str:
        return f"{x:.3f}" if x is not None else "-"

    for row in result["cases"]:
        score = row["score"]
        usage = row["usage"]
        tokens = (
            sum(
                usage[key]
                for key in (
                    "input_tokens",
                    "output_tokens",
                    "cache_read_tokens",
                    "cache_write_tokens",
                )
            )
            if usage["input_tokens"] is not None
            else "?"
        )
        unknown = (row["unsupported_facts"] or 0) + (
            row["source_unconfirmed_facts"] or 0
        )
        print(
            f"{row['case_id']:40} {'OK' if row['outcome_matches'] else 'FAIL':9} "
            f"{str(row['schema_valid']) if row['schema_valid'] is not None else '-':7} "
            f"{fmt(score['field_accuracy'] if score else None):>6} {fmt(score['f1'] if score else None):>6} "
            f"{unknown if row['unsupported_facts'] is not None else '-':>6} {row['latency_ms']:10.1f} "
            f"{tokens:>10} {usage['estimated_cost_usd'] if usage['estimated_cost_usd'] is not None else '?':>10}"
        )
    print("\nSummary:", json.dumps(result["summary"], ensure_ascii=False))
    for failure in result["failures"]:
        print(f"FAIL {failure['case_id']}: {', '.join(failure['reasons'])}")
    print("Quality gate:", "PASS" if result["passed"] else "FAIL")


def probability(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 1:
        raise argparse.ArgumentTypeError("Threshold must be between 0 and 1")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["fake", "anthropic"], default="fake")
    parser.add_argument("--output", type=Path, default=ROOT / "build/eval/report.json")
    parser.add_argument("--min-f1", type=probability, default=0.85)
    parser.add_argument("--min-case-f1", type=probability, default=0.70)
    args = parser.parse_args(argv)
    os.environ["CONTRACTS_DIR"] = str(ROOT / "contracts")
    config = LLMConfig.from_env({**os.environ, "LLM_PROVIDER": args.provider})
    if config.provider == "anthropic" and not config.api_key:
        parser.error(
            "Real evaluation needs ANTHROPIC_API_KEY; use fake for local/PR checks."
        )
    manifest = read_json(FIXTURES / "manifest.json")
    cases = [
        (service, case)
        for service in ("cv", "linkedin", "github")
        for case in manifest[service]
    ]
    cases.append(
        (
            "website",
            {
                "id": "website-unified-classic",
                "outcome": "SUCCESS",
                "input": manifest["profiles"]["unifiedProfile"],
                "expected": manifest["profiles"]["websiteDraft"],
            },
        )
    )
    rows = []
    for service, case in cases:
        try:
            rows.append(run_case(service, case, config))
        except Exception as error:  # noqa: BLE001
            # Setup/fixture errors must fail the gate and still appear in its artifact.
            row = CaseResult(
                case["id"], service, case["outcome"], error_code=type(error).__name__
            )
            row.usage = UsageCapture().report(config.provider == "fake", 0, 0)
            row.notes.append("Fixture or model setup failed before service execution.")
            rows.append(row)
    result = report(rows, args.provider, args.min_f1, args.min_case_f1)
    result["models"] = {
        "extraction": config.model_extraction
        if config.provider == "anthropic"
        else "fake",
        "generation": config.model_generation
        if config.provider == "anthropic"
        else "fake",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print_report(result)
    print(f"JSON report: {args.output}")
    return 0 if result["passed"] else 1
