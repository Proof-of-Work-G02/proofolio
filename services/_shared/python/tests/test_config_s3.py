from typing import Any

from proofolio_worker import S3Client, S3Config, WorkerConfig


def test_config_from_env() -> None:
    env = {
        "AWS_ENDPOINT_URL_SQS": "http://localhost:9324",
        "AWS_ENDPOINT_URL_S3": "http://localhost:9000",
        "S3_ACCESS_KEY_ID": "k",
        "S3_SECRET_ACCESS_KEY": "s",
        "S3_BUCKET_EXTRACTION_RESULTS": "extraction-results",
    }
    cfg = WorkerConfig.from_env("http://q", "cv", env, max_messages=3)
    assert cfg.sqs_endpoint_url == "http://localhost:9324"
    assert cfg.s3 == S3Config("http://localhost:9000", "eu-central-1", "k", "s")
    assert cfg.max_messages == 3


class StubBoto:
    def __init__(self) -> None:
        self.puts: list[dict[str, Any]] = []

    def put_object(self, **kw: Any) -> None:
        self.puts.append(kw)


def test_s3_put_json_sets_content_type() -> None:
    stub = StubBoto()
    S3Client(client=stub).put_json("b", "k.json", {"a": "é"})  # type: ignore[arg-type]
    assert stub.puts[0]["ContentType"] == "application/json"
    assert stub.puts[0]["Body"] == '{"a": "é"}'.encode()
