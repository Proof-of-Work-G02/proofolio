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


def is_known_template(template_id: str) -> bool:
    return template_id in load_registry()


@router.get(
    "/api/templates",
    response_model=TemplateListResponse,
    dependencies=[Depends(require_user)],
)
def list_templates(request: Request) -> TemplateListResponse:
    settings: Settings = request.app.state.settings
    base = str(settings.static_asset_base_url).rstrip("/")
    return TemplateListResponse(
        templates=[
            TemplateSummary.model_validate(
                {
                    "id": item.id,
                    "version": item.version,
                    "name": item.name,
                    "description": item.description,
                    "thumbnailUrl": f"{base}/templates/{item.id}/{item.thumbnail}",
                    "sections": item.sections.model_dump(mode="json"),
                }
            )
            for item in load_registry().values()
        ]
    )


def main() -> None:
    """Validate the registry and print "<id> <version>" lines for the image build."""
    for item in load_registry().values():
        print(item.id, item.version)


if __name__ == "__main__":
    main()
