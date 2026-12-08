"""``GitHubUserData`` -> ``GitHubAnalysisResult`` (AI-14)."""

from __future__ import annotations

from typing import Any

from proofolio_llm import LLMClient

from github_analysis.detect import detect_technologies
from github_analysis.models import GitHubUserData, RepositoryData
from github_analysis.summarize import RepoText, summarize_repositories
from github_analysis.validate import validate_result

MAX_STRUCTURE_ENTRIES = 20


class GitHubAnalyzer:
    """Technologies come from ``detect``; the model only writes summaries and features."""

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm

    def analyze(
        self, data: GitHubUserData, *, job_id: str, task_id: str, username: str
    ) -> dict[str, Any]:
        """Return a valid ``GitHubAnalysisResult``.

        Raises ``PermanentError`` (``AI_OUTPUT_INVALID`` when the model never produced a valid
        answer, ``INTERNAL_ERROR`` if the result we built is not valid) or a transient error.
        """
        texts = summarize_repositories(self._llm, data.repositories)
        result: dict[str, Any] = {
            "schemaVersion": 1,
            "jobId": job_id,
            "taskId": task_id,
            "sourceType": "GITHUB",
            "githubUsername": username,
            "repositories": [_repository(r, texts.get(r.name)) for r in data.repositories],
        }
        validate_result(result)
        return result


def _repository(repo: RepositoryData, text: RepoText | None) -> dict[str, Any]:
    out: dict[str, Any] = {"name": repo.name, "url": repo.url}
    if repo.description and repo.description.strip():
        out["description"] = repo.description.strip()
    if repo.primary_language:
        out["primaryLanguage"] = repo.primary_language
    out["technologies"] = [t.to_json() for t in detect_technologies(repo)]
    structure = [n for n in repo.root_files if not n.startswith(".")][:MAX_STRUCTURE_ENTRIES]
    if structure:
        out["structure"] = structure
    if text:
        out["projectSummary"] = text.summary
        if text.features:
            out["features"] = text.features
    return out
