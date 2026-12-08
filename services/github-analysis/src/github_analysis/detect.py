"""Deterministic technology detection (AI-14).

No model is involved here. A technology is only ever added because of something that can be
pointed at: a language GitHub reports, a topic, a dependency listed in a manifest, a file name,
or a name written in the README. The catalogue below is the closed list of what can be reported,
so text inside a README can never add a technology that is not in it.

Certainty follows Shared Data Contracts §7.4:

* ``OBSERVED``: GitHub reports it, or an inspected file or README states it directly.
* ``INFERRED``: suggested only by a file name (``pom.xml`` suggests Maven).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from github_analysis.models import RepositoryData

MAX_EVIDENCE_PER_TECHNOLOGY = 4
MIN_LANGUAGE_SHARE = 0.05  # a language below 5 % of the bytes is not reported (unless primary)

# GitHub language names that are not a skill on their own, or that have a better name here.
_LANGUAGE_ALIASES = {"Dockerfile": "Docker"}
_IGNORED_LANGUAGES = frozenset({"Makefile", "Batchfile", "CMake", "Roff", "Procfile"})

# File name in the repository root -> technology. Only suggests (INFERRED).
FILE_MARKERS: dict[str, str] = {
    "pom.xml": "Maven",
    "build.gradle": "Gradle",
    "build.gradle.kts": "Gradle",
    "package.json": "Node.js",
    "tsconfig.json": "TypeScript",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker Compose",
    "docker-compose.yaml": "Docker Compose",
    "compose.yaml": "Docker Compose",
    "compose.yml": "Docker Compose",
    "Cargo.toml": "Cargo",
    "go.mod": "Go",
    "requirements.txt": "Python",
    "pyproject.toml": "Python",
    "Pipfile": "Python",
    "setup.py": "Python",
    "Gemfile": "Ruby",
    "composer.json": "Composer",
    "angular.json": "Angular",
    "Makefile": "Make",
}
# Prefixes of file names (configuration files with several extensions).
FILE_PREFIXES: dict[str, str] = {
    "next.config.": "Next.js",
    "vite.config.": "Vite",
    "tailwind.config.": "Tailwind CSS",
    "webpack.config.": "Webpack",
}

# Dependency name (lower case) in package.json -> technology. Explicit in the file: OBSERVED.
NPM_DEPENDENCIES: dict[str, str] = {
    "react": "React",
    "react-native": "React Native",
    "vue": "Vue.js",
    "next": "Next.js",
    "svelte": "Svelte",
    "@angular/core": "Angular",
    "express": "Express",
    "@nestjs/core": "NestJS",
    "typescript": "TypeScript",
    "tailwindcss": "Tailwind CSS",
    "vite": "Vite",
    "webpack": "Webpack",
    "jest": "Jest",
    "vitest": "Vitest",
    "prisma": "Prisma",
    "@prisma/client": "Prisma",
    "electron": "Electron",
    "graphql": "GraphQL",
}
# Package name in requirements.txt / pyproject.toml.
PYTHON_DEPENDENCIES: dict[str, str] = {
    "django": "Django",
    "flask": "Flask",
    "fastapi": "FastAPI",
    "pandas": "pandas",
    "numpy": "NumPy",
    "torch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn",
    "sqlalchemy": "SQLAlchemy",
    "pytest": "pytest",
    "pydantic": "Pydantic",
    "celery": "Celery",
}
# Text in pom.xml / build.gradle.
JVM_DEPENDENCIES: dict[str, str] = {
    "spring-boot": "Spring Boot",
    "junit": "JUnit",
    "hibernate": "Hibernate",
}

# Spelling in a README -> technology (case-sensitive; only spellings that are not ordinary words).
README_NAMES: dict[str, str] = {
    "React": "React",
    "React.js": "React",
    "ReactJS": "React",
    "Vue.js": "Vue.js",
    "Angular": "Angular",
    "Svelte": "Svelte",
    "Next.js": "Next.js",
    "Node.js": "Node.js",
    "Express.js": "Express",
    "Django": "Django",
    "Flask": "Flask",
    "FastAPI": "FastAPI",
    "Spring Boot": "Spring Boot",
    "Docker": "Docker",
    "Kubernetes": "Kubernetes",
    "PostgreSQL": "PostgreSQL",
    "Postgres": "PostgreSQL",
    "MySQL": "MySQL",
    "MongoDB": "MongoDB",
    "Redis": "Redis",
    "GraphQL": "GraphQL",
    "TypeScript": "TypeScript",
    "Tailwind CSS": "Tailwind CSS",
    "AWS": "AWS",
    "Terraform": "Terraform",
    "TensorFlow": "TensorFlow",
    "PyTorch": "PyTorch",
    "Maven": "Maven",
    "Gradle": "Gradle",
}
# GitHub topic (lower case slug) -> technology.
TOPIC_NAMES: dict[str, str] = {
    "react": "React",
    "reactjs": "React",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "angular": "Angular",
    "svelte": "Svelte",
    "nextjs": "Next.js",
    "nodejs": "Node.js",
    "express": "Express",
    "django": "Django",
    "flask": "Flask",
    "fastapi": "FastAPI",
    "spring-boot": "Spring Boot",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "graphql": "GraphQL",
    "typescript": "TypeScript",
    "tailwindcss": "Tailwind CSS",
    "aws": "AWS",
    "terraform": "Terraform",
    "tensorflow": "TensorFlow",
    "pytorch": "PyTorch",
    "machine-learning": "Machine Learning",
    "docker-compose": "Docker Compose",
}

_README_PATTERNS = [
    (re.compile(r"(?<![\w.])" + re.escape(spelling) + r"(?![\w])"), tech)
    for spelling, tech in README_NAMES.items()
]


@dataclass
class DetectedTechnology:
    name: str
    certainty: str = "INFERRED"
    evidence: list[dict[str, str]] = field(default_factory=list)

    def to_json(self) -> dict[str, object]:
        return {"name": self.name, "certainty": self.certainty, "evidence": self.evidence}


class _Collector:
    def __init__(self) -> None:
        self._items: dict[str, DetectedTechnology] = {}

    def add(self, name: str, certainty: str, evidence: dict[str, str]) -> None:
        item = self._items.setdefault(name.lower(), DetectedTechnology(name))
        if certainty == "OBSERVED":
            item.certainty = "OBSERVED"
        if evidence not in item.evidence and len(item.evidence) < MAX_EVIDENCE_PER_TECHNOLOGY:
            item.evidence.append(evidence)

    def result(self) -> list[DetectedTechnology]:
        order = {"OBSERVED": 0, "INFERRED": 1}
        return sorted(self._items.values(), key=lambda t: (order[t.certainty], t.name.lower()))


def detect_technologies(repo: RepositoryData) -> list[DetectedTechnology]:
    """Technologies of one repository, each with at least one piece of evidence."""
    found = _Collector()
    _from_languages(repo, found)
    _from_topics(repo, found)
    _from_file_names(repo, found)
    for path, text in repo.files.items():
        _from_manifest(path, text, found)
    if repo.readme:
        _from_readme(repo.readme, found)
    return found.result()


def _from_languages(repo: RepositoryData, found: _Collector) -> None:
    total = sum(v for v in repo.languages.values() if v > 0)
    primary = repo.primary_language
    for language, size in repo.languages.items():
        if language in _IGNORED_LANGUAGES or size <= 0:
            continue
        if language != primary and total and size / total < MIN_LANGUAGE_SHARE:
            continue
        found.add(
            _LANGUAGE_ALIASES.get(language, language),
            "OBSERVED",
            {"kind": "GITHUB_METADATA", "reference": "languages"},
        )
    if primary and primary not in _IGNORED_LANGUAGES:
        found.add(
            _LANGUAGE_ALIASES.get(primary, primary),
            "OBSERVED",
            {"kind": "GITHUB_METADATA", "reference": "primaryLanguage"},
        )


def _from_topics(repo: RepositoryData, found: _Collector) -> None:
    for topic in repo.topics:
        name = TOPIC_NAMES.get(topic.lower())
        if name:
            found.add(name, "OBSERVED", {"kind": "GITHUB_METADATA", "reference": "topics"})


def _from_file_names(repo: RepositoryData, found: _Collector) -> None:
    for file_name in repo.root_files:
        tech = FILE_MARKERS.get(file_name)
        if tech is None:
            tech = next((t for p, t in FILE_PREFIXES.items() if file_name.startswith(p)), None)
        if tech is None and file_name.endswith(".tf"):
            tech = "Terraform"
        if tech:
            found.add(tech, "INFERRED", {"kind": "FILE_PATH", "path": file_name})


def _from_manifest(path: str, text: str, found: _Collector) -> None:
    evidence = {"kind": "FILE_PATH", "path": path}
    if path == "package.json":
        names = _npm_dependency_names(text)
        for dep, tech in NPM_DEPENDENCIES.items():
            if dep in names:
                found.add(tech, "OBSERVED", evidence)
    elif path in ("requirements.txt", "pyproject.toml"):
        lowered = text.lower()
        for dep, tech in PYTHON_DEPENDENCIES.items():
            if re.search(r"(?<![\w.-])" + re.escape(dep) + r"(?![\w.-])", lowered):
                found.add(tech, "OBSERVED", evidence)
    elif path in ("pom.xml", "build.gradle", "build.gradle.kts"):
        lowered = text.lower()
        for dep, tech in JVM_DEPENDENCIES.items():
            if dep in lowered:
                found.add(tech, "OBSERVED", evidence)


def _npm_dependency_names(text: str) -> set[str]:
    try:
        data = json.loads(text)
    except ValueError:
        return set()
    names: set[str] = set()
    if isinstance(data, dict):
        for key in ("dependencies", "devDependencies", "peerDependencies"):
            section = data.get(key)
            if isinstance(section, dict):
                names.update(str(n).lower() for n in section)
    return names


def _from_readme(readme: str, found: _Collector) -> None:
    for pattern, tech in _README_PATTERNS:
        if pattern.search(readme):
            found.add(tech, "OBSERVED", {"kind": "README", "reference": "README"})
