"""Verify the Caddy origin against real RustFS using disposable object keys."""

import base64
import os
import unittest
from http.client import HTTPConnection
from typing import TYPE_CHECKING, ClassVar
from uuid import uuid4

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError
from stack import s3

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

FIRST_PAGE = b"<!doctype html><h1>First portfolio</h1>"
SECOND_PAGE = b"<!doctype html><h1>Second portfolio</h1>"
CSS = b"body { color: #234; }"
SCRIPT = b"document.documentElement.dataset.loaded = 'yes';"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a0VUAAAAASUVORK5CYII="
)


def fetch(
    host: str, path: str = "/", method: str = "GET", **headers: str
) -> tuple[int, dict[str, str], bytes]:
    connection = HTTPConnection("hosting", 80, timeout=10)
    try:
        connection.request(method, path, headers={"Host": host, **headers})
        response = connection.getresponse()
        response_headers = {key.lower(): value for key, value in response.getheaders()}
        return response.status, response_headers, response.read()
    finally:
        connection.close()


class HostingSmoke(unittest.TestCase):
    first: ClassVar[str]
    second: ClassVar[str]
    unfinished: ClassVar[str]
    site: ClassVar[str]
    bucket: ClassVar[str]
    uploads: ClassVar[str]
    private_key: ClassVar[str]
    admin: ClassVar["S3Client"]
    reader: ClassVar["S3Client"]

    @classmethod
    def setUpClass(cls) -> None:
        test_id = uuid4().hex[:12]
        cls.first = f"hosting-smoke-a-{test_id}"
        cls.second = f"hosting-smoke-b-{test_id}"
        cls.unfinished = f"hosting-smoke-draft-{test_id}"
        cls.site = f"{cls.first}.localtest.me"
        cls.bucket = os.environ["S3_BUCKET_PUBLISHED_WEBSITES"]
        cls.uploads = os.environ["S3_BUCKET_UPLOADS"]
        cls.admin = s3()
        cls.reader = boto3.client(
            "s3",
            endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
            region_name=os.environ["AWS_REGION"],
            aws_access_key_id=os.environ["HOSTING_S3_ACCESS_KEY_ID"],
            aws_secret_access_key=os.environ["HOSTING_S3_SECRET_ACCESS_KEY"],
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )
        cls.addClassCleanup(cls.admin.close)
        cls.addClassCleanup(cls.reader.close)
        cls.private_key = f"hosting-smoke-{test_id}/private.txt"
        for key, body, content_type in (
            (f"{cls.first}/assets/style.css", CSS, "text/css"),
            (f"{cls.first}/assets/site.js", SCRIPT, "text/javascript"),
            (f"{cls.first}/assets/photo.png", PNG, "image/png"),
            (f"{cls.first}/projects/index.html", b"<h1>Projects</h1>", "text/html"),
            (f"{cls.first}/index.html", FIRST_PAGE, "text/html"),
            (f"{cls.second}/index.html", SECOND_PAGE, "text/html"),
            (f"{cls.unfinished}/assets/style.css", CSS, "text/css"),
        ):
            cls.put(cls.bucket, key, body, content_type)
        cls.put(cls.uploads, cls.private_key, b"synthetic upload", "text/plain")

    @classmethod
    def put(cls, bucket: str, key: str, body: bytes, content_type: str) -> None:
        cls.addClassCleanup(cls.admin.delete_object, Bucket=bucket, Key=key)
        cls.admin.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type)

    def test_root_and_nested_indexes(self) -> None:
        for path, body in (("/", FIRST_PAGE), ("/projects/", b"<h1>Projects</h1>")):
            with self.subTest(path=path):
                status, headers, content = fetch(self.site, path)
                self.assertEqual((status, content), (200, body))
                self.assertEqual(headers["content-type"], "text/html")
                self.assertEqual(headers["cache-control"], "no-cache")

    def test_assets_and_media_types(self) -> None:
        for path, body, content_type in (
            ("/assets/style.css", CSS, "text/css"),
            ("/assets/site.js", SCRIPT, "text/javascript"),
            ("/assets/photo.png", PNG, "image/png"),
        ):
            with self.subTest(path=path):
                status, headers, content = fetch(self.site, path)
                self.assertEqual((status, content), (200, body))
                self.assertEqual(headers["content-type"], content_type)
                self.assertEqual(headers["cache-control"], "no-cache")
                self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_asset_is_refetched_under_the_same_slug_after_overwrite(self) -> None:
        path = "/assets/republication.css"
        key = f"{self.first}{path}"
        old, new = b"body { color: red; }", b"body { color: blue; }"
        self.addCleanup(self.admin.delete_object, Bucket=self.bucket, Key=key)
        self.admin.put_object(Bucket=self.bucket, Key=key, Body=old, ContentType="text/css")
        status, headers, body = fetch(self.site, path)
        self.assertEqual((status, body), (200, old))
        self.assertEqual(headers["cache-control"], "no-cache")

        self.admin.put_object(Bucket=self.bucket, Key=key, Body=new, ContentType="text/css")
        status, headers, body = fetch(self.site, path)
        self.assertEqual((status, body), (200, new))
        self.assertEqual(headers["cache-control"], "no-cache")

    def test_head_matches_get(self) -> None:
        status, headers, body = fetch(self.site, "/assets/style.css", "HEAD")
        self.assertEqual((status, body), (200, b""))
        self.assertEqual(headers["content-length"], str(len(CSS)))
        self.assertEqual(headers["content-type"], "text/css")

    def test_portfolios_are_isolated(self) -> None:
        other = f"{self.second}.localtest.me"
        self.assertEqual(fetch(other)[2], SECOND_PAGE)
        self.assertEqual(fetch(other, "/assets/style.css")[0], 404)
        self.assertEqual(fetch(self.site, f"/{self.second}/index.html")[0], 404)

    def test_missing_portfolio_has_friendly_page(self) -> None:
        unknown = f"{self.first}-missing.localtest.me"
        status, headers, body = fetch(unknown)
        self.assertEqual(status, 404)
        self.assertIn(b"Portfolio not found", body)
        self.assertEqual(headers["cache-control"], "no-store")

    def test_unfinished_and_missing_assets_are_hidden(self) -> None:
        self.assertEqual(fetch(f"{self.unfinished}.localtest.me", "/assets/style.css")[0], 404)
        status, _, body = fetch(self.site, "/assets/missing.css")
        self.assertEqual((status, body), (404, b"Asset not found"))

    def test_reserved_and_invalid_hosts(self) -> None:
        for host in (
            "www.localtest.me",
            "-invalid.localtest.me",
            "Mara.localtest.me",
            "mara.localtest.me.example",
        ):
            with self.subTest(host=host):
                self.assertIn(fetch(host)[0], (400, 404))

    def test_traversal_and_ambiguous_paths_are_rejected(self) -> None:
        for path in (
            f"/../{self.second}/index.html",
            f"/%2e%2e/{self.second}/index.html",
            f"/%252e%252e/{self.second}/index.html",
            "/assets%2fstyle.css",
            "//assets/style.css",
        ):
            with self.subTest(path=path):
                self.assertIn(fetch(self.site, path)[0], (400, 404))

    def test_browser_credentials_do_not_affect_public_hosting(self) -> None:
        status, headers, body = fetch(
            self.site, Cookie="pf_session=synthetic-session", Authorization="Bearer synthetic"
        )
        self.assertEqual((status, body), (200, FIRST_PAGE))
        self.assertNotIn("set-cookie", headers)
        self.assertEqual(fetch(self.site, method="POST")[0], 405)

    def test_direct_anonymous_requests_are_denied(self) -> None:
        anonymous = boto3.client(
            "s3",
            endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
            config=Config(signature_version=UNSIGNED, s3={"addressing_style": "path"}),
        )
        self.addCleanup(anonymous.close)
        with self.assertRaises(ClientError) as error:
            anonymous.get_object(Bucket=self.bucket, Key=f"{self.first}/index.html")
        self.assertEqual(error.exception.response["ResponseMetadata"]["HTTPStatusCode"], 403)

    def test_reader_can_only_read_published_objects(self) -> None:
        response = self.reader.get_object(Bucket=self.bucket, Key=f"{self.first}/index.html")
        with response["Body"] as body:
            self.assertEqual(body.read(), FIRST_PAGE)
        write_key = f"{self.first}/reader-must-not-write.txt"
        self.addCleanup(self.admin.delete_object, Bucket=self.bucket, Key=write_key)
        for action, operation in (
            ("list", lambda: self.reader.list_objects_v2(Bucket=self.bucket)),
            (
                "write",
                lambda: self.reader.put_object(Bucket=self.bucket, Key=write_key, Body=b"test"),
            ),
            (
                "read uploads",
                lambda: self.reader.get_object(Bucket=self.uploads, Key=self.private_key),
            ),
        ):
            with self.subTest(action=action):
                with self.assertRaises(ClientError) as error:
                    operation()
                self.assertEqual(
                    error.exception.response["ResponseMetadata"]["HTTPStatusCode"], 403
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
