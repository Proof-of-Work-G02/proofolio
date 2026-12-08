"""GitHub API client: a user's public repositories, as data for the analysis (AI-13).

* One server-side credential (``GITHUB_TOKEN``) for every request. A user's own token is never
  used. The token is only placed in the request header and is never logged or put in an error.
* Public data only. Forks are left out unless the user starred them.
* Caps (config): ``max_repos`` repositories, ``max_files_per_repo`` key files per repository.
* A rate limit raises ``GitHubRateLimited`` (transient) with the wait time; an unknown user raises
  ``GitHubUserNotFound`` (``SOURCE_NOT_FOUND``).
* Responses for one username are cached for a short time to save quota.
* HTTP goes through a ``Transport`` so the tests can use recorded responses (no network).
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

from proofolio_contracts.models import ErrorCode
from proofolio_worker import PermanentError, TransientError

from github_analysis.config import GitHubConfig
from github_analysis.errors import GitHubRateLimited, GitHubUserNotFound
from github_analysis.models import GitHubProfile, GitHubUserData, RepositoryData

log = logging.getLogger("github_analysis.client")

_PAGE_SIZE = 100
_MAX_PAGES = 5  # at most 500 repositories are listed; the cap applies after filtering


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]  # keys in lower case
    body: bytes


class Transport(Protocol):
    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse: ...


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    """Default transport (standard library only). Raises ``TransientError`` on network errors."""
    if not url.startswith("https://") and not url.startswith("http://localhost"):
        raise ValueError("the GitHub API is only called over https")
    request = urllib.request.Request(url, headers=dict(headers), method="GET")  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
            return HttpResponse(resp.status, _lower(resp.headers.items()), resp.read())
    except urllib.error.HTTPError as err:
        return HttpResponse(err.code, _lower(err.headers.items()), err.read())
    except (urllib.error.URLError, TimeoutError, OSError):
        # Never include the exception text: it can contain the URL, never the token.
        raise TransientError("GitHub could not be reached.") from None


def _lower(items: Any) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in items}


@dataclass
class _CacheEntry:
    expires_at: float
    value: GitHubUserData = field(repr=False)


class GitHubClient:
    def __init__(
        self,
        config: GitHubConfig,
        transport: Transport = urllib_transport,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._cfg = config
        self._transport = transport
        self._clock = clock
        self._cache: dict[str, _CacheEntry] = {}

    # -- public API ---------------------------------------------------------------------

    def fetch_user(self, username: str) -> GitHubUserData:
        """Profile, repositories, languages, topics, README and key files of a public user."""
        key = username.strip().lower()
        if not key or not all(c.isalnum() or c == "-" for c in key):
            raise GitHubUserNotFound(username[:64])
        now = self._clock()
        hit = self._cache.get(key)
        if hit and hit.expires_at > now:
            return hit.value
        data = self._fetch(key)
        if self._cfg.cache_ttl_seconds > 0:
            self._cache[key] = _CacheEntry(now + self._cfg.cache_ttl_seconds, data)
        return data

    # -- fetching -----------------------------------------------------------------------

    def _fetch(self, username: str) -> GitHubUserData:
        user = self._get_json(f"/users/{username}", not_found=GitHubUserNotFound(username))
        profile = _profile(user)
        listed = self._list_repositories(username)
        starred = self._starred(username) if any(r.get("fork") for r in listed) else set()
        kept = [r for r in listed if not r.get("fork") or r.get("full_name") in starred]
        kept.sort(key=lambda r: str(r.get("pushed_at") or ""), reverse=True)
        chosen = kept[: self._cfg.max_repos]
        repositories = [self._repository(r) for r in chosen]
        return GitHubUserData(profile, repositories, skipped_repositories=len(listed) - len(chosen))

    def _list_repositories(self, username: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for page in range(1, _MAX_PAGES + 1):
            batch = self._get_json(
                f"/users/{username}/repos?type=owner&sort=pushed&direction=desc"
                f"&per_page={_PAGE_SIZE}&page={page}"
            )
            if not isinstance(batch, list):
                raise TransientError("GitHub returned an unexpected repository list.")
            # The users endpoint returns public repositories only; check anyway.
            out += [
                r
                for r in batch
                if isinstance(r, dict)
                and not r.get("private")
                and r.get("visibility", "public") == "public"
                and not r.get("disabled")
            ]
            if len(batch) < _PAGE_SIZE:
                break
        return out

    def _starred(self, username: str) -> set[str]:
        batch = self._get_json(f"/users/{username}/starred?per_page={_PAGE_SIZE}")
        if not isinstance(batch, list):
            return set()
        return {str(r.get("full_name")) for r in batch if isinstance(r, dict)}

    def _repository(self, raw: dict[str, Any]) -> RepositoryData:
        full_name = str(raw["full_name"])
        base = f"/repos/{full_name}"
        languages = self._get_json(f"{base}/languages", skip_on={403, 404, 451}) or {}
        readme = self._readme(base)
        root = self._get_json(f"{base}/contents", skip_on={403, 404, 451})
        root_files = (
            sorted(str(e["name"]) for e in root if isinstance(e, dict) and "name" in e)
            if isinstance(root, list)
            else []
        )
        files = self._key_files(base, root if isinstance(root, list) else [])
        return RepositoryData(
            name=str(raw.get("name") or full_name.split("/")[-1]),
            full_name=full_name,
            url=str(raw.get("html_url") or f"https://github.com/{full_name}"),
            description=_text(raw.get("description")),
            primary_language=_text(raw.get("language")),
            languages={str(k): int(v) for k, v in languages.items()}
            if isinstance(languages, dict)
            else {},
            topics=[str(t) for t in raw.get("topics") or []],
            pushed_at=_text(raw.get("pushed_at")),
            fork=bool(raw.get("fork")),
            stars=int(raw.get("stargazers_count") or 0),
            readme=readme,
            root_files=root_files,
            files=files,
        )

    def _readme(self, base: str) -> str | None:
        raw = self._get_json(f"{base}/readme", skip_on={403, 404, 451})
        text = _decode(raw)
        return text[: self._cfg.max_readme_chars] if text is not None else None

    def _key_files(self, base: str, root: list[Any]) -> dict[str, str]:
        present = {
            str(e.get("name")): e for e in root if isinstance(e, dict) and e.get("type") == "file"
        }
        out: dict[str, str] = {}
        for name in self._cfg.key_files:
            if len(out) >= self._cfg.max_files_per_repo:
                break
            entry = present.get(name)
            if entry is None or int(entry.get("size") or 0) > self._cfg.max_file_bytes:
                continue
            text = _decode(self._get_json(f"{base}/contents/{name}", skip_on={403, 404, 451}))
            if text is not None:
                out[name] = text
        return out

    # -- HTTP ---------------------------------------------------------------------------

    def _get_json(
        self,
        path: str,
        *,
        not_found: PermanentError | None = None,
        skip_on: set[int] | None = None,
    ) -> Any:
        """GET and parse. ``skip_on`` statuses return ``None`` (the item is just missing)."""
        headers = {
            "Authorization": f"Bearer {self._cfg.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "proofolio-github-analysis",
        }
        resp = self._transport(self._cfg.api_url + path, headers, self._cfg.timeout_seconds)
        status = resp.status
        if status == 200:
            try:
                return json.loads(resp.body)
            except ValueError:
                raise TransientError("GitHub returned an unreadable answer.") from None
        self._raise_if_rate_limited(resp)
        if status == 404 and not_found is not None:
            raise not_found
        if skip_on and status in skip_on:
            return None
        if status in (401, 403):
            # Our credential is wrong or lacks access: a deployment problem, not the user's.
            log.error("GitHub rejected the server credential (HTTP %s)", status)
            raise PermanentError(ErrorCode.INTERNAL_ERROR, "GitHub access is not configured.")
        if status >= 500 or status == 408:
            raise TransientError(f"GitHub is unavailable (HTTP {status}).")
        raise PermanentError(ErrorCode.INTERNAL_ERROR, f"Unexpected GitHub answer (HTTP {status}).")

    def _raise_if_rate_limited(self, resp: HttpResponse) -> None:
        h = resp.headers
        limited = resp.status == 429 or (
            resp.status == 403
            and (h.get("x-ratelimit-remaining") == "0" or "retry-after" in h or _is_secondary(resp))
        )
        if not limited:
            return
        wait = 60.0
        if "retry-after" in h:
            wait = _seconds(h["retry-after"], wait)
        elif "x-ratelimit-reset" in h:
            wait = max(_seconds(h["x-ratelimit-reset"], 0.0) - self._clock(), 1.0)
        wait = min(wait, self._cfg.max_rate_limit_wait_seconds)
        log.warning("GitHub rate limit reached; wait %.0f s", wait)
        raise GitHubRateLimited(wait)


def _is_secondary(resp: HttpResponse) -> bool:
    return b"rate limit" in resp.body[:2000].lower()


def _seconds(value: str, default: float) -> float:
    try:
        return float(value)
    except ValueError:
        return default


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _decode(raw: Any) -> str | None:
    """File content from the contents/readme endpoints (base64). ``None`` if unusable."""
    if not isinstance(raw, dict) or raw.get("encoding") != "base64":
        return None
    try:
        return base64.b64decode(str(raw.get("content", "")), validate=False).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None


def _profile(user: Any) -> GitHubProfile:
    if not isinstance(user, dict) or not user.get("login"):
        raise TransientError("GitHub returned an unexpected profile.")
    return GitHubProfile(
        login=str(user["login"]),
        name=_text(user.get("name")),
        bio=_text(user.get("bio")),
        company=_text(user.get("company")),
        location=_text(user.get("location")),
        blog=_text(user.get("blog")),
        html_url=str(user.get("html_url") or f"https://github.com/{user['login']}"),
        public_repos=int(user.get("public_repos") or 0),
        followers=int(user.get("followers") or 0),
    )
