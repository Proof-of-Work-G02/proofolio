"""GET /api/templates and the bundled registry."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource

from core_backend.auth import require_user
from core_backend.config import Settings
from core_backend.templates import is_known_template, load_registry

ROOT = Path(__file__).resolve().parents[3]
SCHEMAS = ROOT / "contracts" / "schemas"


def contract(name: str) -> Draft202012Validator:
    registry: Registry[Any] = Registry()
    for path in SCHEMAS.rglob("*.schema.json"):
        schema = json.loads(path.read_text(encoding="utf-8"))
        registry = registry.with_resource(schema["$id"], Resource.from_contents(schema))
    target = json.loads((SCHEMAS / name).read_text(encoding="utf-8"))
    return Draft202012Validator(target, registry=registry)


def test_registry_entries_are_valid_manifests() -> None:
    entries = json.loads(
        (ROOT / "packages" / "templates" / "registry.json").read_text(encoding="utf-8")
    )
    validator = contract("website/template-manifest.schema.json")
    for entry in entries:
        validator.validate(entry)


def test_templates_are_served_without_a_database_query(app: FastAPI) -> None:
    def no_database() -> None:
        raise AssertionError("templates must not touch the database")

    # The session lookup is the only database use on this route.
    app.dependency_overrides[require_user] = lambda: None
    app.state.session_factory = no_database

    response = TestClient(app).get("/api/templates")

    assert response.status_code == 200
    body = response.json()
    contract("http/template-list-response.schema.json").validate(body)
    assert [item["id"] for item in body["templates"]] == ["classic", "minimal"]
    assert body["templates"][0]["thumbnailUrl"] == (
        "https://static.localhost/templates/classic/1.0.1/thumbnail.webp"
    )


def test_templates_require_a_session(client: TestClient) -> None:
    response = client.get("/api/templates")

    assert response.status_code == 401


def test_is_known_template() -> None:
    assert is_known_template("classic")
    assert is_known_template("minimal")
    assert not is_known_template("unknown")


def test_registry_keeps_releases_and_lists_latest_per_template(
    app: FastAPI, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifests = json.loads(
        (ROOT / "packages" / "templates" / "registry.json").read_text(
            encoding="utf-8"
        )
    )
    classic_releases = [item for item in manifests if item["id"] == "classic"]
    minimal = next(item for item in manifests if item["id"] == "minimal")
    newer_classic = {**classic_releases[-1], "version": "1.1.0"}
    path = tmp_path / "registry.json"
    path.write_text(
        json.dumps([*classic_releases, newer_classic, minimal]), encoding="utf-8"
    )
    monkeypatch.setenv("TEMPLATE_REGISTRY_PATH", str(path))
    app.dependency_overrides[require_user] = lambda: None
    app.state.session_factory = lambda: None

    response = TestClient(app).get("/api/templates")

    assert response.status_code == 200
    assert [
        (item["id"], item["version"]) for item in response.json()["templates"]
    ] == [
        ("classic", "1.1.0"),
        ("minimal", "1.0.0"),
    ]
    assert response.json()["templates"][0]["thumbnailUrl"] == (
        "https://static.localhost/templates/classic/1.1.0/thumbnail.webp"
    )
    assert [
        item.version for item in load_registry() if item.id == "classic"
    ] == ["1.0.0", "1.0.1", "1.1.0"]


def test_registry_is_read_once_and_rejects_bad_manifests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "registry.json"
    entry = load_registry()[0].model_dump(
        mode="json", exclude_none=True
    )
    path.write_text(json.dumps([entry]), encoding="utf-8")
    monkeypatch.setenv("TEMPLATE_REGISTRY_PATH", str(path))
    assert is_known_template(entry["id"])

    path.unlink()
    assert is_known_template(entry["id"])  # Served from memory.

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"id": "classic"}]), encoding="utf-8")
    monkeypatch.setenv("TEMPLATE_REGISTRY_PATH", str(bad))
    with pytest.raises(ValidationError):
        load_registry()


def test_asset_base_url_must_be_https(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STATIC_ASSET_BASE_URL", "http://static.localhost")

    with pytest.raises(ValidationError):
        Settings()
