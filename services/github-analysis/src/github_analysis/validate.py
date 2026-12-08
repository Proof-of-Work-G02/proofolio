"""The output check of the GitHub analysis (AI-14): schema plus the evidence rule.

The schema already demands ``evidence`` with at least one entry. This adds what a schema cannot
say: an evidence entry has to say *where* (a ``FILE_PATH`` names the path, the other kinds name a
reference or a URL), and a technology the result does not back up is rejected, not repaired.
"""

from __future__ import annotations

from typing import Any

from jsonschema import Draft202012Validator
from proofolio_contracts.models import ErrorCode
from proofolio_llm import bundle_schema, load_schema
from proofolio_worker import PermanentError

_VALIDATOR: Draft202012Validator | None = None


class ResultInvalid(PermanentError):
    """The result we built does not match the contract. A bug in this service, not in the data.

    The message holds paths only, never values, so no repository text reaches an event or a log.
    """

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        shown = "; ".join(problems[:3])
        super().__init__(
            ErrorCode.INTERNAL_ERROR,
            f"the GitHub analysis result is not valid ({len(problems)} problem(s): {shown})",
        )


def _schema_validator() -> Draft202012Validator:
    global _VALIDATOR
    if _VALIDATOR is None:
        _VALIDATOR = Draft202012Validator(bundle_schema(load_schema("extraction/github-result")))
    return _VALIDATOR


def evidence_problems(result: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    repositories = result.get("repositories")
    if not isinstance(repositories, list):
        return problems
    for i, repo in enumerate(repositories):
        technologies = repo.get("technologies") if isinstance(repo, dict) else None
        for j, tech in enumerate(technologies or []):
            where = f"/repositories/{i}/technologies/{j}"
            evidence = tech.get("evidence") if isinstance(tech, dict) else None
            if not isinstance(evidence, list) or not evidence:
                problems.append(f"{where}/evidence (a technology needs at least one evidence)")
                continue
            for k, entry in enumerate(evidence):
                if not isinstance(entry, dict):
                    continue
                kind = entry.get("kind")
                if kind == "FILE_PATH" and not entry.get("path"):
                    problems.append(f"{where}/evidence/{k} (FILE_PATH needs a path)")
                elif kind != "FILE_PATH" and not (entry.get("reference") or entry.get("url")):
                    problems.append(f"{where}/evidence/{k} ({kind} needs a reference or url)")
    return problems


def validate_result(result: dict[str, Any]) -> None:
    """Raise ``ResultInvalid`` unless ``result`` is a valid ``GitHubAnalysisResult`` and every
    technology is backed by evidence."""
    problems = [
        "/" + "/".join(map(str, e.absolute_path)) + f" ({e.validator})"
        for e in sorted(_schema_validator().iter_errors(result), key=lambda e: str(e.path))
    ]
    problems += evidence_problems(result)
    if problems:
        raise ResultInvalid(problems)
