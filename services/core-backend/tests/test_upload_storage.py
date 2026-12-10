import io

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from core_backend.upload_storage import S3UploadStorage


@pytest.mark.parametrize("failures", [0, 2, 3])
def test_s3_put_is_private_and_retries_are_bounded(
    monkeypatch: pytest.MonkeyPatch,
    failures: int,
) -> None:
    delays: list[float] = []
    monkeypatch.setattr("core_backend.upload_storage.time.sleep", delays.append)
    client = boto3.client(
        "s3",
        region_name="eu-central-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    file = io.BytesIO(b"%PDF-1.7")
    params = {
        "Bucket": "portfolio-uploads",
        "Key": "user/job/cv.pdf",
        "Body": file,
        "ContentType": "application/pdf",
    }
    with Stubber(client) as stub:
        for _ in range(failures):
            stub.add_client_error(
                "put_object",
                "ServiceUnavailable",
                http_status_code=503,
                expected_params=params,
            )
        if failures < 3:
            stub.add_response("put_object", {}, expected_params=params)
            S3UploadStorage(client, "portfolio-uploads").put(
                "user/job/cv.pdf", file, "application/pdf"
            )
        else:
            with pytest.raises(ClientError):
                S3UploadStorage(client, "portfolio-uploads").put(
                    "user/job/cv.pdf", file, "application/pdf"
                )
        stub.assert_no_pending_responses()
    assert len(delays) == min(failures, 2)
    for attempt, delay in enumerate(delays):
        assert 0.75 * 2**attempt <= delay <= 1.25 * 2**attempt
    client.close()


def test_access_denied_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    delays: list[float] = []
    monkeypatch.setattr("core_backend.upload_storage.time.sleep", delays.append)
    client = boto3.client(
        "s3",
        region_name="eu-central-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
    )
    with Stubber(client) as stub:
        stub.add_client_error(
            "delete_object",
            "AccessDenied",
            http_status_code=403,
            expected_params={"Bucket": "portfolio-uploads", "Key": "key"},
        )
        with pytest.raises(ClientError):
            S3UploadStorage(client, "portfolio-uploads").delete("key")
        stub.assert_no_pending_responses()
    assert delays == []
    client.close()
