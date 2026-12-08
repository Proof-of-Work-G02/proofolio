"""GitHub Analysis Service. AI-13: the GitHub API client."""

from github_analysis.client import GitHubClient, HttpResponse, Transport, urllib_transport
from github_analysis.config import ConfigError, GitHubConfig
from github_analysis.errors import GitHubRateLimited, GitHubUserNotFound
from github_analysis.models import GitHubProfile, GitHubUserData, RepositoryData

__all__ = [
    "ConfigError",
    "GitHubClient",
    "GitHubConfig",
    "GitHubProfile",
    "GitHubRateLimited",
    "GitHubUserData",
    "GitHubUserNotFound",
    "HttpResponse",
    "RepositoryData",
    "Transport",
    "urllib_transport",
]
