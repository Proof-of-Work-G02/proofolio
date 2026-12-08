"""A transport that replays recorded GitHub responses. No network."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from github_analysis import GitHubConfig, HttpResponse

RECORDED = Path(__file__).parent / "recorded"
TOKEN = "ghp_test_token_value_123"


class RecordedTransport:
    def __init__(self, recorded: dict[str, Any]) -> None:
        self.recorded = recorded
        self.calls: list[tuple[str, dict[str, str]]] = []

    @classmethod
    def load(cls, name: str = "example-user") -> RecordedTransport:
        return cls(json.loads((RECORDED / f"{name}.json").read_text(encoding="utf-8")))

    def __call__(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        path = url.removeprefix("https://api.github.com")
        self.calls.append((path, dict(headers)))
        entry = self.recorded.get(path)
        if entry is None:
            return HttpResponse(404, {}, b'{"message": "Not Found"}')
        return HttpResponse(entry["status"], entry["headers"], json.dumps(entry["body"]).encode())


def config(**overrides: Any) -> GitHubConfig:
    return GitHubConfig(token=TOKEN, **overrides)
