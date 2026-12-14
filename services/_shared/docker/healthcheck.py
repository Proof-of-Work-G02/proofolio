"""Check access to the worker's input queue without consuming a message."""

import os
import sys

import boto3
from botocore.config import Config

sqs = boto3.client(
    "sqs",
    region_name=os.environ.get("AWS_REGION", "eu-central-1"),
    endpoint_url=os.environ.get("AWS_ENDPOINT_URL_SQS") or None,
    config=Config(connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 1}),
)
sqs.get_queue_attributes(QueueUrl=os.environ[sys.argv[1]], AttributeNames=["QueueArn"])
