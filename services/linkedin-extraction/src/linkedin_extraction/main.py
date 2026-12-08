"""``python -m linkedin_extraction``: run the LinkedIn PDF extraction worker."""

from __future__ import annotations

import os

from proofolio_llm import create_llm_client
from proofolio_worker import S3Client, SqsPublisher, Worker, WorkerConfig, configure_logging

from linkedin_extraction.extractor import LinkedInExtractor
from linkedin_extraction.handler import LinkedInExtractionHandler, LinkedInServiceConfig


def main() -> None:
    configure_logging("linkedin-extraction")
    config = WorkerConfig.from_env(
        os.environ["SQS_QUEUE_URL_LINKEDIN_EXTRACTION"], "linkedin-extraction"
    )
    store = S3Client(config.s3)
    handler = LinkedInExtractionHandler(
        LinkedInExtractor(create_llm_client()),
        store,
        SqsPublisher(endpoint_url=config.sqs_endpoint_url, region=config.region),
        LinkedInServiceConfig.from_env(),
    )
    Worker(config, handler, store=store).run()


if __name__ == "__main__":
    main()
