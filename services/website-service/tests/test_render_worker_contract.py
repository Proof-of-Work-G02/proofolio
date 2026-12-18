"""Contract test for the render worker (FE-33), run against the real container.

Start the worker first, for example ``docker compose -f infra/compose/docker-compose.yml up -d
render-worker``, then set ``RENDER_WORKER_URL`` (``http://localhost:8010``). Optionally set
``RENDER_WORKER_LAMBDA_URL`` to the Lambda runtime emulator of the same image
(``docker run -p 9000:8080 <image>`` -> ``http://localhost:9000``) to check that the Lambda entry
point returns the same files. Skipped when ``RENDER_WORKER_URL`` is not set.
"""

import base64
import copy
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from proofolio_http_auth.signing import sign_request

from website_service.validation import validator

ROOT = Path(__file__).resolve().parents[3]
CONTRACTS = ROOT / "contracts"
RENDER_WORKER_URL = os.environ.get("RENDER_WORKER_URL", "")
LAMBDA_URL = os.environ.get("RENDER_WORKER_LAMBDA_URL", "")
SECRET = os.environ.get("INTERNAL_SERVICE_SECRET", "change-me-local-only")

pytestmark = pytest.mark.skipif(
    not RENDER_WORKER_URL, reason="RENDER_WORKER_URL is not set (start the render worker first)"
)


@pytest.fixture(autouse=True)
def contracts_location(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTRACTS_DIR", str(CONTRACTS))


def example_request() -> dict[str, Any]:
    path = CONTRACTS / "examples" / "render-request.json"
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def post_render(payload: dict[str, Any], *, secret: str = SECRET) -> httpx.Response:
    body = json.dumps(payload).encode()
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "X-Service-Timestamp": timestamp,
        "X-Service-Signature": sign_request(secret, "POST", "/render", timestamp, body),
    }
    return httpx.post(f"{RENDER_WORKER_URL}/render", content=body, headers=headers, timeout=15)


def test_health() -> None:
    response = httpx.get(f"{RENDER_WORKER_URL}/health", timeout=5)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_render_returns_static_files() -> None:
    response = post_render(example_request())

    assert response.status_code == 200
    body = response.json()
    validator("http/render-response").validate(body)
    assert response.headers["X-Renderer-Version"] == body["rendererVersion"]
    paths = [file["path"] for file in body["files"]]
    assert paths[-1] == "index.html"
    assert "assets/style.css" in paths
    html = base64.b64decode(body["files"][-1]["contentBase64"]).decode()
    assert "<title>Alex Popescu</title>" in html
    assert '<link rel="stylesheet" href="assets/style.css" />' in html
    assert "<script" not in html


def test_unsigned_or_wrongly_signed_requests_are_rejected() -> None:
    unsigned = httpx.post(f"{RENDER_WORKER_URL}/render", json=example_request(), timeout=5)
    wrong = post_render(example_request(), secret="not-the-secret")

    for response in (unsigned, wrong):
        assert response.status_code == 401
        validator("http/error-response").validate(response.json())
        assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_unknown_template_version_is_not_found() -> None:
    payload = example_request() | {"templateVersion": "9.9.9"}

    response = post_render(payload)

    assert response.status_code == 404
    validator("http/error-response").validate(response.json())
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_invalid_draft_lists_the_schema_errors() -> None:
    payload = example_request()
    draft = copy.deepcopy(payload["draft"])
    del draft["content"]["sections"][0]["data"]["title"]
    payload["draft"] = draft

    response = post_render(payload)

    assert response.status_code == 422
    error = response.json()["error"]
    validator("http/error-response").validate(response.json())
    assert error["code"] == "VALIDATION_ERROR"
    assert {"field": "draft.content.sections[0].data.title"}.items() <= error["details"][0].items()


@pytest.mark.skipif(not LAMBDA_URL, reason="RENDER_WORKER_LAMBDA_URL is not set")
def test_lambda_entry_point_returns_the_same_files() -> None:
    payload = example_request()

    invoked = httpx.post(
        f"{LAMBDA_URL}/2015-03-31/functions/function/invocations", json=payload, timeout=15
    )

    assert invoked.status_code == 200
    validator("http/render-response").validate(invoked.json())
    assert invoked.json() == post_render(payload).json()
