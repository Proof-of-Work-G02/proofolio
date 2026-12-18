import json
import time
from copy import deepcopy
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from proofolio_contracts.models import ErrorCode
from proofolio_http_auth import sign_request
from pydantic import AnyHttpUrl, PostgresDsn, SecretStr

from website_service.config import Settings
from website_service.edit import EditRejected, apply_section_update
from website_service.main import create_app

SECRET = "edit-test-secret"

DRAFT: dict[str, Any] = {
    "schemaVersion": 1,
    "content": {
        "sections": [
            {"id": "hero", "type": "HERO", "data": {"title": "Alex Popescu"}},
            {"id": "about", "type": "ABOUT", "data": {"text": "Old text."}},
            {
                "id": "projects",
                "type": "PROJECTS",
                "data": {"items": [{"name": "api", "url": "https://github.com/a/api"}]},
            },
        ]
    },
}


def test_replaces_only_the_named_section() -> None:
    original = deepcopy(DRAFT)
    edited: Any = apply_section_update(DRAFT, "about", {"text": "New text.", "location": "Cluj"})
    sections = edited["content"]["sections"]
    assert sections[1] == {
        "id": "about",
        "type": "ABOUT",
        "data": {"text": "New text.", "location": "Cluj"},
    }
    assert sections[0] == original["content"]["sections"][0]
    assert sections[2] == original["content"]["sections"][2]
    assert DRAFT == original  # the stored draft is not mutated


def test_unknown_section_is_not_found() -> None:
    with pytest.raises(EditRejected) as raised:
        apply_section_update(DRAFT, "experience", {"items": []})
    assert raised.value.code == ErrorCode.NOT_FOUND


@pytest.mark.parametrize(
    ("section_id", "data", "field"),
    [
        ("about", {}, "data"),
        ("about", {"text": ""}, "text"),
        ("about", {"text": "ok", "extra": 1}, "data"),
        ("projects", {"items": []}, "items"),
        ("projects", {"items": [{"name": "x", "url": "javascript:alert(1)"}]}, "items.0.url"),
        ("projects", {"items": [{"description": "no name"}]}, "items.0"),
    ],
)
def test_invalid_section_data_is_a_validation_error(
    section_id: str, data: dict[str, Any], field: str
) -> None:
    with pytest.raises(EditRejected) as raised:
        apply_section_update(DRAFT, section_id, data)
    assert raised.value.code == ErrorCode.VALIDATION_ERROR
    assert raised.value.details
    assert field in {d.field for d in raised.value.details}


def _client() -> TestClient:
    return TestClient(
        create_app(
            Settings(
                database_url=PostgresDsn("postgresql://localhost/proofolio"),
                internal_service_secret=SecretStr(SECRET),
                sqs_queue_url_website_generation=AnyHttpUrl("http://localhost/website-generation"),
                sqs_dlq_url_website_generation=AnyHttpUrl(
                    "http://localhost/website-generation-dlq"
                ),
                sqs_queue_url_website_publishing=AnyHttpUrl("http://localhost/website-publishing"),
                sqs_queue_url_processing_results=AnyHttpUrl("http://localhost/processing-results"),
            )
        )
    )


def _put(client: TestClient, website_id: str, section_id: str, body: bytes, signed: bool = True):  # type: ignore[no-untyped-def]
    actor = str(uuid4())
    target = f"/internal/websites/{website_id}/sections/{section_id}"
    timestamp = str(int(time.time()))
    headers = {
        "X-Service-Timestamp": timestamp,
        "X-Actor-User-Id": actor,
        "X-Service-Signature": sign_request(SECRET, "PUT", target, timestamp, body, actor)
        if signed
        else "v1=bad",
        "Content-Type": "application/json",
    }
    return client.put(target, content=body, headers=headers)


def test_unsigned_request_is_rejected_before_touching_the_database() -> None:
    body = json.dumps({"data": {"text": "x"}}).encode()
    response = _put(_client(), str(uuid4()), "about", body, signed=False)
    assert response.status_code == 401


def test_body_without_an_object_is_rejected_before_touching_the_database() -> None:
    response = _put(_client(), str(uuid4()), "about", b'{"data": "text"}')
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_malformed_ids_are_not_found() -> None:
    body = b'{"data": {"text": "x"}}'
    assert _put(_client(), "not-a-uuid", "about", body).status_code == 404
    assert _put(_client(), str(uuid4()), "Bad_Id", body).status_code == 404
