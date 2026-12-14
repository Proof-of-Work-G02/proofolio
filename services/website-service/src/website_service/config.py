from proofolio_db.config import DatabaseSettings
from pydantic import AnyHttpUrl, Field, SecretStr


class Settings(DatabaseSettings):
    internal_service_secret: SecretStr = Field(min_length=1)
    log_level: str = "INFO"
    website_service_port: int = Field(default=8001, ge=1, le=65535)
    aws_region: str = "eu-central-1"
    aws_endpoint_url_sqs: AnyHttpUrl | None = None
    sqs_queue_url_website_generation: AnyHttpUrl
    sqs_dlq_url_website_generation: AnyHttpUrl
    sqs_queue_url_website_publishing: AnyHttpUrl
    sqs_queue_url_processing_results: AnyHttpUrl
