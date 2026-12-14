"""Website templates from the bundled registry (Template System Spec §3, §7).

registry.json is a list of template manifests. It is read from disk once and kept
in memory; templates are never stored in the database.
"""

import json
import os
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from proofolio_contracts.models import (
    TemplateListResponse,
    TemplateManifest,
    TemplateSummary,
)

from core_backend.auth import require_user
from core_backend.config import Settings

router = APIRouter()


def registry_path() -> Path:
    """TEMPLATE_REGISTRY_PATH in the image, otherwise the monorepo package."""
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
                "Duplicate template version in registry: "
                f"{manifest.id}@{manifest.version}"
            )
        seen_versions.add(key)
        templates.append(manifest)
    return tuple(templates)


def load_registry() -> tuple[TemplateManifest, ...]:
    return _load(registry_path())


def is_known_template(template_id: str) -> bool:
    return any(item.id == template_id for item in load_registry())


@router.get(
    "/api/templates",
    response_model=TemplateListResponse,
    dependencies=[Depends(require_user)],
)
def list_templates(request: Request) -> TemplateListResponse:
    settings: Settings = request.app.state.settings
    base = str(settings.static_asset_base_url).rstrip("/")
    latest_by_id: dict[str, TemplateManifest] = {}
    for item in load_registry():
        latest_by_id[item.id] = item
    return TemplateListResponse(
        templates=[
            TemplateSummary.model_validate(
                {
                    "id": item.id,
                    "version": item.version,
                    "name": item.name,
                    "description": item.description,
                    "thumbnailUrl": (
                        f"{base}/templates/{item.id}/{item.version}/{item.thumbnail}"
                    ),
                    "sections": item.sections.model_dump(mode="json"),
                }
            )
            for item in latest_by_id.values()
        ]
    )


def main() -> None:
    """Validate the registry and print "<id> <version>" lines for the image build."""
    for item in load_registry():
        print(item.id, item.version)


if __name__ == "__main__":
    main()
