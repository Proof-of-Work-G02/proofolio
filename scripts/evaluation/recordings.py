"""Replay AI-8's synthetic GitHub recordings; never access the live GitHub API.

The recordings predate AI-13's /contents endpoint and pushed sorting. Translate
those two recorded representations without inventing file contents. All other
unrecorded requests fail rather than escape to the network.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from github_analysis import GitHubClient, GitHubConfig, HttpResponse


class Replay:
    def __init__(self, fixtures: Path, recording: str) -> None:
        self.fixtures = fixtures
        raw = json.loads((fixtures / recording).read_text(encoding="utf-8"))
        self.entries = {
            self.key(e["request"]["path"], e["request"]["query"]): e["response"]
            for e in raw["recordings"]
            if e["request"]["method"] == "GET"
        }
        self.root_entries: dict[str, list[dict[str, Any]]] = {}

    @staticmethod
    def key(
        path: str, query: Mapping[str, str]
    ) -> tuple[str, tuple[tuple[str, str], ...]]:
        return path, tuple(sorted(query.items()))

    def body(self, entry: dict[str, Any]) -> bytes:
        return (self.fixtures / entry["bodyFile"]).read_bytes()

    def __call__(
        self, url: str, headers: Mapping[str, str], timeout: float
    ) -> HttpResponse:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != "api.github.com":
            raise AssertionError("Unexpected recorded GitHub host")
        path = parsed.path
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        entry = self.entries.get(self.key(path, query))
        if entry is not None:
            return HttpResponse(entry["status"], entry["headers"], self.body(entry))
        if path.endswith("/repos") and query == {
            "type": "owner",
            "sort": "pushed",
            "direction": "desc",
            "per_page": "100",
            "page": "1",
        }:
            entry = self.entries[
                self.key(
                    path,
                    {
                        "type": "owner",
                        "sort": "updated",
                        "per_page": "100",
                        "page": "1",
                    },
                )
            ]
            rows = json.loads(self.body(entry))
            rows.sort(key=lambda r: r.get("pushed_at") or "", reverse=True)
            return HttpResponse(
                entry["status"], entry["headers"], json.dumps(rows).encode()
            )
        if path.endswith("/contents") and not query:
            entry = self.entries[
                self.key(
                    path.removesuffix("/contents") + "/git/trees/HEAD",
                    {"recursive": "1"},
                )
            ]
            tree = json.loads(self.body(entry))["tree"]
            rows = [
                {
                    "name": item["path"],
                    "type": "dir" if item["type"] == "tree" else "file",
                    "size": item.get("size", 0),
                }
                for item in tree
                if "/" not in item["path"]
            ]
            self.root_entries[path] = rows
            return HttpResponse(200, {}, json.dumps(rows).encode())
        if "/contents/" in path and not query:
            root, filename = path.rsplit("/", 1)
            if any(
                row["name"] == filename and row["type"] == "file"
                for row in self.root_entries.get(root, [])
            ):
                # Tree proves existence, but AI-8 did not record every manifest's body.
                # Return unavailable contents, not a fabricated manifest.
                return HttpResponse(404, {}, b'{"message":"Content not recorded"}')
        raise AssertionError("Unrecorded GitHub request")

    def client(self) -> GitHubClient:
        return GitHubClient(
            GitHubConfig(token="fixture-only", cache_ttl_seconds=0),
            transport=self,
            clock=lambda: 0.0,
        )
