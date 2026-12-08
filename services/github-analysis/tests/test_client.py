from __future__ import annotations

import logging

import pytest
from proofolio_contracts.models import ErrorCode
from proofolio_worker import PermanentError, TransientError

from github_analysis import (
    ConfigError,
    GitHubClient,
    GitHubConfig,
    GitHubRateLimited,
    GitHubUserNotFound,
)
from tests.support import TOKEN, RecordedTransport, config


def client(transport: RecordedTransport, **overrides: object) -> GitHubClient:
    return GitHubClient(config(**overrides), transport)


def test_normal_user() -> None:
    data = client(RecordedTransport.load()).fetch_user("example-user")
    assert data.profile.login == "example-user"
    assert data.profile.name == "Example User"
    assert data.profile.blog is None  # empty string becomes None
    api = next(r for r in data.repositories if r.name == "portfolio-api")
    assert api.primary_language == "Java"
    assert api.languages == {"Java": 9000, "Dockerfile": 120}
    assert api.topics == ["spring", "api"]
    assert api.readme and api.readme.startswith("# portfolio-api")
    assert set(api.files) == {"pom.xml", "Dockerfile"}  # package.json is over the size limit
    assert api.files["Dockerfile"].startswith("FROM")
    assert "src" in api.root_files and "README.md" in api.root_files
    assert api.url == "https://github.com/example-user/portfolio-api"


def test_repositories_newest_first_and_capped() -> None:
    data = client(RecordedTransport.load()).fetch_user("example-user")
    assert len(data.repositories) == 15
    pushed = [r.pushed_at or "" for r in data.repositories]
    assert pushed == sorted(pushed, reverse=True)
    assert data.skipped_repositories == 19 - 15  # 20 listed, 1 plain fork out, 5 over the cap


def test_forks_only_when_starred() -> None:
    data = client(RecordedTransport.load()).fetch_user("example-user")
    names = [r.name for r in data.repositories]
    assert "starred-fork" in names
    assert "plain-fork" not in names


def test_cap_is_configurable() -> None:
    data = client(RecordedTransport.load(), max_repos=3).fetch_user("example-user")
    assert len(data.repositories) == 3


def test_file_cap_enforced() -> None:
    t = RecordedTransport.load()
    data = client(t, max_files_per_repo=1).fetch_user("example-user")
    api = next(r for r in data.repositories if r.name == "portfolio-api")
    assert list(api.files) == ["Dockerfile"]  # key-file order: Dockerfile comes before pom.xml
    downloaded = [p for p, _ in t.calls if "/contents/" in p]
    assert downloaded == ["/repos/example-user/portfolio-api/contents/Dockerfile"]


def test_no_files_downloaded_when_cap_is_zero() -> None:
    t = RecordedTransport.load()
    client(t, max_files_per_repo=0).fetch_user("example-user")
    assert not [p for p, _ in t.calls if "/contents/" in p]


def test_readme_is_cut() -> None:
    data = client(RecordedTransport.load(), max_readme_chars=10).fetch_user("example-user")
    api = next(r for r in data.repositories if r.name == "portfolio-api")
    assert api.readme == "# portfolio"[:10]


def test_missing_readme_is_none() -> None:
    data = client(RecordedTransport.load()).fetch_user("example-user")
    other = next(r for r in data.repositories if r.name != "portfolio-api")
    assert other.readme is None


def test_not_found() -> None:
    t = RecordedTransport({})
    with pytest.raises(GitHubUserNotFound) as err:
        client(t).fetch_user("nobody-here")
    assert isinstance(err.value, PermanentError)
    assert err.value.code == ErrorCode.SOURCE_NOT_FOUND


def test_bad_username_is_not_sent_to_github() -> None:
    t = RecordedTransport({})
    with pytest.raises(GitHubUserNotFound):
        client(t).fetch_user("../orgs/x")
    assert t.calls == []


def _limited(status: int, headers: dict[str, str], body: object = None) -> RecordedTransport:
    return RecordedTransport(
        {"/users/example-user": {"status": status, "headers": headers, "body": body or {}}}
    )


def test_rate_limit_with_reset_time() -> None:
    t = _limited(403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1000090"})
    c = GitHubClient(config(), t, clock=lambda: 1_000_000.0)
    with pytest.raises(GitHubRateLimited) as err:
        c.fetch_user("example-user")
    assert isinstance(err.value, TransientError)
    assert err.value.retry_after_seconds == 90
    assert err.value.code == ErrorCode.EXTERNAL_RATE_LIMITED


def test_rate_limit_with_retry_after() -> None:
    with pytest.raises(GitHubRateLimited) as err:
        client(_limited(429, {"retry-after": "42"})).fetch_user("example-user")
    assert err.value.retry_after_seconds == 42


def test_secondary_rate_limit_without_headers() -> None:
    body = {"message": "You have exceeded a secondary rate limit."}
    with pytest.raises(GitHubRateLimited) as err:
        client(_limited(403, {}, body)).fetch_user("example-user")
    assert err.value.retry_after_seconds == 60


def test_rate_limit_wait_is_capped() -> None:
    with pytest.raises(GitHubRateLimited) as err:
        client(_limited(429, {"retry-after": "99999"})).fetch_user("example-user")
    assert err.value.retry_after_seconds == 3600


def test_rate_limit_in_the_middle_of_a_fetch() -> None:
    t = RecordedTransport.load()
    t.recorded["/repos/example-user/portfolio-api/languages"] = {
        "status": 429,
        "headers": {"retry-after": "5"},
        "body": {},
    }
    with pytest.raises(GitHubRateLimited):
        client(t).fetch_user("example-user")


def test_server_error_is_transient() -> None:
    with pytest.raises(TransientError):
        client(_limited(502, {})).fetch_user("example-user")


def test_bad_server_credential_is_permanent_internal_error() -> None:
    with pytest.raises(PermanentError) as err:
        client(_limited(401, {})).fetch_user("example-user")
    assert err.value.code == ErrorCode.INTERNAL_ERROR


def test_server_token_on_every_request() -> None:
    t = RecordedTransport.load()
    client(t).fetch_user("example-user")
    assert len(t.calls) > 10
    assert all(h["Authorization"] == f"Bearer {TOKEN}" for _, h in t.calls)


def test_token_never_logged_or_in_errors(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client(RecordedTransport.load()).fetch_user("example-user")
    for transport in (_limited(429, {"retry-after": "1"}), _limited(401, {})):
        with pytest.raises((GitHubRateLimited, PermanentError)) as err:
            client(transport).fetch_user("example-user")
        assert TOKEN not in str(err.value)
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(config())


def test_cache_saves_requests_until_it_expires() -> None:
    now = [100.0]
    t = RecordedTransport.load()
    c = GitHubClient(config(cache_ttl_seconds=60), t, clock=lambda: now[0])
    first = c.fetch_user("Example-User")
    calls = len(t.calls)
    assert c.fetch_user("example-user") is first
    assert len(t.calls) == calls
    now[0] += 61
    c.fetch_user("example-user")
    assert len(t.calls) > calls


def test_cache_can_be_turned_off() -> None:
    t = RecordedTransport.load()
    c = GitHubClient(config(cache_ttl_seconds=0), t)
    c.fetch_user("example-user")
    calls = len(t.calls)
    c.fetch_user("example-user")
    assert len(t.calls) == 2 * calls


def test_failed_fetch_is_not_cached() -> None:
    t = _limited(429, {"retry-after": "1"})
    c = client(t)
    for _ in range(2):
        with pytest.raises(GitHubRateLimited):
            c.fetch_user("example-user")
    assert len(t.calls) == 2


def test_config_from_env() -> None:
    cfg = GitHubConfig.from_env({"GITHUB_TOKEN": " t ", "GITHUB_MAX_REPOS": "7"})
    assert cfg.token == "t" and cfg.max_repos == 7 and cfg.max_files_per_repo == 5
    with pytest.raises(ConfigError):
        GitHubConfig.from_env({})
    with pytest.raises(ConfigError):
        GitHubConfig.from_env({"GITHUB_TOKEN": "t", "GITHUB_MAX_REPOS": "many"})
    with pytest.raises(ConfigError):
        GitHubConfig.from_env({"GITHUB_TOKEN": "t", "GITHUB_MAX_REPOS": "0"})
