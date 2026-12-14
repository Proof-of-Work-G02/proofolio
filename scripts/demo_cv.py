"""Submit the mounted synthetic CV and print its stored result. Run via make demo-cv."""

import json
import os
import time
from pathlib import Path
from uuid import uuid4

from proofolio_contracts.models import CVExtractionResult, CvExtractRequested
from proofolio_worker import S3Client, SqsPublisher, new_event_fields


def main() -> None:
    job_id = str(uuid4())
    task_id = str(uuid4())
    user_id = str(uuid4())
    request = CvExtractRequested(
        **new_event_fields(),
        event="cv.extract.requested",
        jobId=job_id,
        taskId=task_id,
        userId=user_id,
        cvS3Key=f"{user_id}/{job_id}/cv.pdf",
        attempt=1,
    )
    store = S3Client()
    store.put_object(
        os.environ["S3_BUCKET_UPLOADS"],
        request.cvS3Key,
        Path("/demo/cv.pdf").read_bytes(),
        "application/pdf",
    )
    publisher = SqsPublisher(
        endpoint_url=os.environ["AWS_ENDPOINT_URL_SQS"],
        region=os.environ["AWS_REGION"],
    )
    publisher.publish(os.environ["SQS_QUEUE_URL_CV_EXTRACTION"], request)

    bucket = os.environ["S3_BUCKET_EXTRACTION_RESULTS"]
    key = f"{job_id}/{task_id}/cv.json"
    print(f"Submitted {task_id}. Waiting for s3://{bucket}/{key}", flush=True)
    deadline = time.monotonic() + 300
    while not store.exists(bucket, key):
        if time.monotonic() >= deadline:
            raise SystemExit(f"Timed out waiting for {key}. Check docker compose logs cv-extraction.")
        time.sleep(1)

    data = store.get_json(bucket, key)
    result = CVExtractionResult.model_validate(data)
    if (result.jobId, result.taskId) != (job_id, task_id):
        raise SystemExit(f"The result at {key} belongs to another request.")
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
