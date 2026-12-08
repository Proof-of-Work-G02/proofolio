"""What the GitHub client returns. Plain data; AI-14 turns it into ``GitHubAnalysisResult``."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class GitHubProfile:
    login: str
    name: str | None
    bio: str | None
    company: str | None
    location: str | None
    blog: str | None
    html_url: str
    public_repos: int
    followers: int


@dataclass(frozen=True)
class RepositoryData:
    name: str
    full_name: str
    url: str
    description: str | None
    primary_language: str | None
    languages: dict[str, int]  # language -> bytes, as GitHub reports them
    topics: list[str]
    pushed_at: str | None
    fork: bool
    stars: int
    readme: str | None  # cut to the configured length
    root_files: list[str]  # names in the repository root (files and directories)
    files: dict[str, str] = field(default_factory=dict)  # key file path -> text


@dataclass(frozen=True)
class GitHubUserData:
    profile: GitHubProfile
    repositories: list[RepositoryData]
    skipped_repositories: int = 0  # public repositories left out by the caps and the fork rule
