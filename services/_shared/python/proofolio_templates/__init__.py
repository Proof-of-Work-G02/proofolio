"""Load the bundled, versioned template manifests."""

import json
import os
from functools import lru_cache
from pathlib import Path

from proofolio_contracts.models import TemplateManifest


def registry_path() -> Path:
    configured = os.environ.get("TEMPLATE_REGISTRY_PATH")
    if configured:
        return Path(configured)
    for root in (Path.cwd(), *Path.cwd().parents):
        candidate = root / "packages" / "templates" / "registry.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Template registry not found; set TEMPLATE_REGISTRY_PATH")


@lru_cache(maxsize=4)
def _load(path: Path) -> dict[str, TemplateManifest]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Template registry must be a non-empty list of manifests")
    templates: dict[str, TemplateManifest] = {}
    for entry in entries:
        manifest = TemplateManifest.model_validate(entry)
        if manifest.id in templates:
            raise ValueError(f"Duplicate template id in registry: {manifest.id}")
        templates[manifest.id] = manifest
    return templates


def load_registry() -> dict[str, TemplateManifest]:
    return _load(registry_path())
