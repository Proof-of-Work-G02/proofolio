"""GitHub client settings, all from environment variables (names match ``.env.example``)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field


class ConfigError(ValueError):
    """A setting is missing or invalid. A deployment mistake, not a runtime failure."""


# Files that identify technologies. Only these are downloaded, only from the repository root.
KEY_FILES = (
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Dockerfile",
    "pom.xml",
)


@dataclass(frozen=True)
class GitHubConfig:
    token: str = field(default="", repr=False)  # never printed, never logged
    api_url: str = "https://api.github.com"
    max_repos: int = 15  # most recently pushed public repositories
    max_files_per_repo: int = 5  # key files downloaded per repository
    max_file_bytes: int = 100_000  # a larger key file is skipped
    max_readme_chars: int = 20_000  # a longer README is cut
    cache_ttl_seconds: float = 300.0  # per username; 0 turns the cache off
    timeout_seconds: float = 20.0
    max_rate_limit_wait_seconds: float = 3600.0  # a longer wait is reported as 1 hour at most
    key_files: tuple[str, ...] = KEY_FILES

    def __post_init__(self) -> None:
        if not self.token:
            raise ConfigError("GITHUB_TOKEN is required")
        if self.max_repos < 1 or self.max_files_per_repo < 0:
            raise ConfigError("GITHUB_MAX_REPOS must be 1 or more, GITHUB_MAX_FILES 0 or more")
        if self.max_file_bytes < 1 or self.max_readme_chars < 1:
            raise ConfigError("file and README limits must be positive")
        if self.cache_ttl_seconds < 0 or self.timeout_seconds <= 0:
            raise ConfigError("cache TTL must not be negative and the timeout must be positive")

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GitHubConfig:
        e = os.environ if env is None else env

        def number(key: str, default: float) -> float:
            raw = e.get(key, "").strip()
            if not raw:
                return default
            try:
                return float(raw)
            except ValueError:
                raise ConfigError(f"{key} must be a number") from None

        return cls(
            token=e.get("GITHUB_TOKEN", "").strip(),
            api_url=(e.get("GITHUB_API_URL", "").strip() or cls.api_url).rstrip("/"),
            max_repos=int(number("GITHUB_MAX_REPOS", cls.max_repos)),
            max_files_per_repo=int(number("GITHUB_MAX_FILES_PER_REPO", cls.max_files_per_repo)),
            max_file_bytes=int(number("GITHUB_MAX_FILE_BYTES", cls.max_file_bytes)),
            max_readme_chars=int(number("GITHUB_MAX_README_CHARS", cls.max_readme_chars)),
            cache_ttl_seconds=number("GITHUB_CACHE_TTL_SECONDS", cls.cache_ttl_seconds),
            timeout_seconds=number("GITHUB_TIMEOUT_SECONDS", cls.timeout_seconds),
        )
