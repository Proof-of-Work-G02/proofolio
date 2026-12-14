"""Load the bundled, versioned template manifests (Template System Spec §3, §7).

registry.json lists every released version, ordered by template id and ascending
SemVer. It is read from disk once and kept in memory.
"""

import json
import os
from functools import lru_cache
from pathlib import Path

from proofolio_contracts.models import TemplateManifest


def registry_path() -> Path:
    """TEMPLATE_REGISTRY_PATH in an image, otherwise the monorepo package."""
    configured = os.environ.get("TEMPLATE_REGISTRY_PATH")
    if configured:
        return Path(configured)
    for root in (Path.cwd(), *Path.cwd().parents):
        candidate = root / "packages" / "templates" / "registry.json"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Template registry not found; set TEMPLATE_REGISTRY_PATH")


@lru_cache(maxsize=4)
def _load(path: Path) -> tuple[TemplateManifest, ...]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("Template registry must be a non-empty list of manifests")
    templates: list[TemplateManifest] = []
    seen_versions: set[tuple[str, str]] = set()
    for entry in entries:
        manifest = TemplateManifest.model_validate(entry)
        key = (manifest.id, manifest.version)
        if key in seen_versions:
            raise ValueError(
                f"Duplicate template version in registry: {manifest.id}@{manifest.version}"
            )
        seen_versions.add(key)
        templates.append(manifest)
    return tuple(templates)


def load_registry() -> tuple[TemplateManifest, ...]:
    """Every released template version, in registry order."""
    return _load(registry_path())


def latest_templates() -> dict[str, TemplateManifest]:
    """The latest released version of each template, keyed by template id.

    The registry is in ascending SemVer order per id, so the last entry wins.
    """
    latest: dict[str, TemplateManifest] = {}
    for manifest in load_registry():
        latest[manifest.id] = manifest
    return latest
