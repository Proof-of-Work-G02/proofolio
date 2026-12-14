"""Website templates from the bundled registry (Template System Spec §3, §7).

registry.json is a list of template manifests. It is read from disk once and kept
in memory; templates are never stored in the database.
"""

from fastapi import APIRouter, Depends, Request
from proofolio_contracts.models import TemplateListResponse, TemplateSummary
from proofolio_templates import latest_templates
from proofolio_templates import load_registry as load_registry
from proofolio_templates import registry_path as registry_path

from core_backend.auth import require_user
from core_backend.config import Settings

router = APIRouter()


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
            for item in latest_templates().values()
        ]
    )


def main() -> None:
    """Validate the registry and print "<id> <version>" lines for the image build."""
    for item in load_registry():
        print(item.id, item.version)


if __name__ == "__main__":
    main()
