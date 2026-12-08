"""``python -m github_analysis``: run the GitHub analysis worker."""

from __future__ import annotations

import os

from proofolio_llm import create_llm_client
from proofolio_worker import S3Client, SqsPublisher, Worker, WorkerConfig, configure_logging

from github_analysis.analyzer import GitHubAnalyzer
from github_analysis.client import GitHubClient
from github_analysis.config import GitHubConfig
from github_analysis.handler import GitHubAnalysisHandler, GitHubServiceConfig


def main() -> None:
    configure_logging("github-analysis")
    config = WorkerConfig.from_env(os.environ["SQS_QUEUE_URL_GITHUB_ANALYSIS"], "github-analysis")
    store = S3Client(config.s3)
    handler = GitHubAnalysisHandler(
        GitHubClient(GitHubConfig.from_env()),  # the server GITHUB_TOKEN, never a user token
        GitHubAnalyzer(create_llm_client()),
        SqsPublisher(endpoint_url=config.sqs_endpoint_url, region=config.region),
        GitHubServiceConfig.from_env(),
    )
    Worker(config, handler, store=store).run()


if __name__ == "__main__":
    main()
