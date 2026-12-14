"""Corroborate the source projections against raw fixture data.

These are conservative deterministic checks, not a semantic hallucination oracle.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from github_analysis.models import GitHubUserData, RepositoryData

from .metrics import compact, unsupported_count

# File names alone justify INFERRED, never OBSERVED. Independent from the detector's
# output: a technology must be bound to the exact repo and claimed evidence.
_FILE_HINTS = {
    "pom.xml": "Maven",
    "build.gradle": "Gradle",
    "build.gradle.kts": "Gradle",
    "package.json": "Node.js",
    "tsconfig.json": "TypeScript",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker Compose",
    "docker-compose.yaml": "Docker Compose",
    "compose.yml": "Docker Compose",
    "compose.yaml": "Docker Compose",
    "requirements.txt": "Python",
    "pyproject.toml": "Python",
    "Pipfile": "Python",
    "setup.py": "Python",
    "Cargo.toml": "Cargo",
    "go.mod": "Go",
    "Gemfile": "Ruby",
    "composer.json": "Composer",
    "angular.json": "Angular",
    "Makefile": "Make",
}
_PREFIX_HINTS = {
    "next.config.": "Next.js",
    "vite.config.": "Vite",
    "tailwind.config.": "Tailwind CSS",
    "webpack.config.": "Webpack",
}


def _technology_evidence(
    repo: RepositoryData, name: str, entry: dict[str, Any]
) -> tuple[bool, bool]:
    """Return (traceable evidence, direct observation)."""
    kind = entry.get("kind")
    target = entry.get("reference")
    tech = compact(name)
    if not tech:
        return False, False
    if kind == "GITHUB_METADATA":
        if target == "primaryLanguage":
            candidates = [repo.primary_language or ""]
        elif target == "languages":
            candidates = [k for k, size in repo.languages.items() if size > 0]
        elif target == "topics":
            candidates = repo.topics
        else:
            return False, False
        matches = any(
            compact("Docker" if k == "Dockerfile" else k) == tech for k in candidates
        )
        return matches, matches
    if kind == "README":
        # AI-14 currently emits the README reference, not a fabricated line number.
        matches = (
            target == "README"
            and bool(repo.readme)
            and tech in compact(repo.readme or "")
        )
        return matches, matches
    if kind == "FILE_PATH":
        path = entry.get("path")
        if not isinstance(path, str) or path not in repo.root_files:
            return False, False
        direct = path in repo.files and tech in compact(repo.files[path])
        hint = _FILE_HINTS.get(path) or next(
            (v for k, v in _PREFIX_HINTS.items() if path.startswith(k)), ""
        )
        if path.endswith(".tf"):
            hint = "Terraform"
        return direct or compact(hint) == tech, direct
    return False, False


def github_evidence_problems(data: GitHubUserData, actual: list[dict[str, Any]]) -> int:
    count = 0
    known = {repo.name: repo for repo in data.repositories}
    for item in actual:
        repo = known.get(item["name"])
        if repo is None:
            count += 1
            continue
        for tech in item.get("technologies", []):
            observations = [
                _technology_evidence(repo, tech["name"], e) for e in tech["evidence"]
            ]
            count += sum(not traceable for traceable, _ in observations)
            if tech["certainty"] == "OBSERVED" and not any(
                direct for _, direct in observations
            ):
                count += 1
        # All synthetic golden summaries/features are present in README/description.
        text = compact((repo.readme or "") + " " + (repo.description or ""))
        for value in [item.get("projectSummary"), *item.get("features", [])]:
            if isinstance(value, str) and compact(value) not in text:
                count += 1
    return count


def _source_links(profile: dict[str, Any]) -> list[dict[str, str]]:
    result = []
    for url in profile.get("links", []):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            continue
        host = parsed.hostname
        label = {"linkedin.com": "LinkedIn", "github.com": "GitHub"}.get(
            host.removeprefix("www."), host
        )
        result.append({"url": url, "label": label})
    return result


def website_evidence_problems(
    profile: dict[str, Any], sections: list[dict[str, Any]]
) -> int:
    # Bind facts to original source entities, not just any string on the page.
    links = _source_links(profile)
    projections = {
        "HERO": {
            "title": profile.get("fullName"),
            "subtitle": profile.get("headline"),
            "links": links,
        },
        "ABOUT": {"text": profile.get("summary"), "location": profile.get("location")},
        "CONTACT": {
            "email": profile.get("email"),
            "phone": profile.get("phone"),
            "links": links,
        },
        "EXPERIENCE": {"items": profile.get("workExperience", [])},
        "EDUCATION": {"items": profile.get("education", [])},
        "PROJECTS": {"items": profile.get("projects", [])},
        "SKILLS": {"items": profile.get("skills", [])},
    }
    return sum(
        unsupported_count(projections.get(section["type"], {}), section["data"])
        for section in sections
    )
