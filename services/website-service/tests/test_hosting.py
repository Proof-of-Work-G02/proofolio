import io
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.response import StreamingBody
from starlette.testclient import TestClient

from website_service.hosting import create_origin, hostname_slug, object_path
from website_service.slugs import RESERVED_SLUGS


@pytest.mark.parametrize("slug", ["a", "mara-2", "7", "a" * 63])
def test_valid_hostname_matches_the_publisher(slug: str) -> None:
    assert hostname_slug(f"{slug}.localtest.me") == slug
    assert hostname_slug(f"{slug}.localtest.me:8080") == slug


@pytest.mark.parametrize("slug", sorted(RESERVED_SLUGS))
def test_reserved_slugs_are_never_routed(slug: str) -> None:
    assert hostname_slug(f"{slug}.localtest.me") is None


@pytest.mark.parametrize(
    "authority",
    [
        "localtest.me",
        "mara.localtest.me.example",
        "mara.example.localtest.me",
        "mara.localtest.me.",
        "Mara.localtest.me",
        "-mara.localtest.me",
        "mara-.localtest.me",
        "mara_safe.localtest.me",
        "mará.localtest.me",
        f"{'a' * 64}.localtest.me",
        "mara.localtest.me:0",
        "mara.localtest.me:65536",
        "mara.localtest.me:bad",
    ],
)
def test_unexpected_hosts_are_rejected(authority: str) -> None:
    assert hostname_slug(authority) is None


@pytest.mark.parametrize(
    "path",
    [
        b"/../index.html",
        b"/%2e%2e/index.html",
        b"/%252e%252e/index.html",
        b"/assets%2findex.html",
        b"/assets%5cindex.html",
        b"//index.html",
        b"/assets/./index.html",
        b"/%00",
        b"/bad%escape",
    ],
)
def test_ambiguous_paths_are_rejected_without_normalization(path: bytes) -> None:
    assert object_path(path) is None


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (b"/", "index.html"),
        (b"/projects/", "projects/index.html"),
        (b"/assets/style%2Ecss", "assets/style.css"),
    ],
)
def test_directory_index_and_asset_paths(path: bytes, expected: str) -> None:
    assert object_path(path) == expected


class Storage:
    def __init__(self) -> None:
        self.objects = {
            "mara/index.html": (b"<h1>Mara</h1>", "text/html; charset=utf-8"),
            "mara/assets/style.css": (b"body {}", "text/css"),
            "unfinished/assets/style.css": (b"body {}", "text/css"),
        }
        self.calls: list[tuple[str, str, str]] = []
        self.available = True
        self.stream: io.BytesIO | None = None

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(("HEAD", Bucket, Key))
        return self._metadata(Key)

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(("GET", Bucket, Key))
        metadata = self._metadata(Key)
        self.stream = io.BytesIO(self.objects[Key][0])
        return {**metadata, "Body": StreamingBody(self.stream, metadata["ContentLength"])}

    def _metadata(self, key: str) -> dict[str, Any]:
        if not self.available:
            raise EndpointConnectionError(endpoint_url="http://s3:9000")
        if key not in self.objects:
            raise ClientError({"Error": {"Code": "403", "Message": "Access denied"}}, "Read")
        data, content_type = self.objects[key]
        return {"ContentLength": len(data), "ContentType": content_type}


def test_get_head_and_browser_headers_are_separate_from_storage() -> None:
    storage = Storage()
    with TestClient(
        create_origin(storage, "private"), base_url="http://mara.localtest.me"
    ) as client:
        html = client.get("/", headers={"Cookie": "pf_session=example", "Authorization": "example"})
        css = client.head("/assets/style.css")
    assert html.status_code == 200 and html.text == "<h1>Mara</h1>"
    assert html.headers["cache-control"] == "no-cache"
    assert html.headers["x-content-type-options"] == "nosniff"
    assert "set-cookie" not in html.headers
    assert css.status_code == 200 and css.content == b""
    assert css.headers["content-type"] == "text/css"
    assert css.headers["content-length"] == str(len(b"body {}"))
    assert css.headers["cache-control"] == "no-cache"
    assert storage.stream is not None and storage.stream.closed
    assert storage.calls == [
        ("GET", "private", "mara/index.html"),
        ("HEAD", "private", "mara/index.html"),
        ("HEAD", "private", "mara/assets/style.css"),
    ]


def test_unpublished_prefix_and_storage_errors_have_safe_responses() -> None:
    storage = Storage()
    with TestClient(create_origin(storage, "private")) as client:
        response = client.get("/assets/style.css", headers={"Host": "unfinished.localtest.me"})
        assert response.status_code == 404 and "Portfolio not found" in response.text
        assert storage.calls == [("HEAD", "private", "unfinished/index.html")]
        missing = client.get("/assets/no.css", headers={"Host": "mara.localtest.me"})
        assert missing.status_code == 404 and missing.text == "Asset not found"
        count = len(storage.calls)
        assert client.get("/", headers={"Host": "www.localtest.me"}).status_code == 404
        assert client.get("/", headers={"Host": "mara.example.test"}).status_code == 404
        assert client.post("/", headers={"Host": "mara.localtest.me"}).status_code == 405
        assert len(storage.calls) == count
        storage.available = False
        failure = client.get("/", headers={"Host": "mara.localtest.me"})
    assert failure.status_code == 503
    assert failure.text == "Portfolio temporarily unavailable"
    assert failure.headers["cache-control"] == "no-store"
