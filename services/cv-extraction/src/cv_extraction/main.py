"""``python -m cv_extraction``: run the CV extraction worker."""

from __future__ import annotations

import os

from proofolio_llm import create_llm_client
from proofolio_worker import S3Client, SqsPublisher, Worker, WorkerConfig, configure_logging

from cv_extraction.extractor import CvExtractor
from cv_extraction.handler import CvExtractionHandler, CvServiceConfig
from cv_extraction.prepare import CVPrepareConfig


def main() -> None:
    configure_logging("cv-extraction")
    config = WorkerConfig.from_env(os.environ["SQS_QUEUE_URL_CV_EXTRACTION"], "cv-extraction")
    store = S3Client(config.s3)
    handler = CvExtractionHandler(
        CvExtractor(create_llm_client(), CVPrepareConfig.from_env()),
        store,
        SqsPublisher(endpoint_url=config.sqs_endpoint_url, region=config.region),
        CvServiceConfig.from_env(),
    )
    Worker(config, handler, store=store).run()


if __name__ == "__main__":
    main()
