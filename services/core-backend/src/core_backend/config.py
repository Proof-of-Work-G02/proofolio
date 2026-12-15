from typing import Annotated, Literal

from proofolio_db.config import DatabaseSettings
from pydantic import AnyHttpUrl, Field, SecretStr, field_validator

NonEmptyString = Annotated[str, Field(min_length=1)]
NonEmptySecret = Annotated[SecretStr, Field(min_length=1)]


class Settings(DatabaseSettings):
    upload_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    aws_region: str = "eu-central-1"
    s3_access_key_id: str | None = None
    s3_secret_access_key: SecretStr | None = None
    app_env: Literal["local", "dev", "prod"] = "prod"
    google_oauth_client_id: str = ""
    google_oauth_client_secret: SecretStr = SecretStr("")
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    oauth_redirect_base_url: AnyHttpUrl
    aws_endpoint_url_s3: AnyHttpUrl | None = None
    s3_bucket_uploads: NonEmptyString
    s3_bucket_extraction_results: NonEmptyString
    s3_bucket_published_websites: NonEmptyString
    aws_endpoint_url_sqs: AnyHttpUrl | None = None
    sqs_queue_url_cv_extraction: AnyHttpUrl
    sqs_queue_url_github_analysis: AnyHttpUrl
    sqs_queue_url_linkedin_extraction: AnyHttpUrl
    sqs_queue_url_website_generation: AnyHttpUrl
    sqs_queue_url_website_publishing: AnyHttpUrl
    sqs_queue_url_processing_results: AnyHttpUrl
    sqs_dlq_url_cv_extraction: AnyHttpUrl
    sqs_dlq_url_github_analysis: AnyHttpUrl
    sqs_dlq_url_linkedin_extraction: AnyHttpUrl
    sqs_dlq_url_website_generation: AnyHttpUrl
    sqs_dlq_url_website_publishing: AnyHttpUrl
    sqs_dlq_url_processing_results: AnyHttpUrl
    # DLQ listener and job watchdog (Failure Handling Design §4.3, §6.4).
    dlq_poll_interval_seconds: float = Field(default=60, gt=0)
    watchdog_interval_seconds: float = Field(default=30, gt=0)
    watchdog_queued_timeout_seconds: float = Field(default=5 * 60, gt=0)
    watchdog_processing_timeout_seconds: float = Field(default=30 * 60, gt=0)
    watchdog_aggregating_timeout_seconds: float = Field(default=5 * 60, gt=0)
    watchdog_generating_timeout_seconds: float = Field(default=30 * 60, gt=0)
    watchdog_publishing_timeout_seconds: float = Field(default=10 * 60, gt=0)
    frontend_url: AnyHttpUrl
    website_service_url: AnyHttpUrl
    static_asset_base_url: AnyHttpUrl
    session_secret: NonEmptySecret
    internal_service_secret: NonEmptySecret
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Prometheus metrics on their own port, never on the public API (BE-23).
    # Unset: no metrics endpoint.
    core_metrics_port: int | None = Field(default=None, ge=1, le=65535)

    @field_validator("static_asset_base_url")
    @classmethod
    def validate_asset_base_url(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        # thumbnailUrl must be https in the HTTP contract.
        if url.scheme != "https" or url.query or url.fragment:
            raise ValueError("STATIC_ASSET_BASE_URL must be an https URL")
        return url

    @field_validator("frontend_url")
    @classmethod
    def validate_frontend_origin(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        if url.path != "/" or url.query or url.fragment or url.username or url.password:
            raise ValueError("FRONTEND_URL must be an HTTP origin")
        return url

    @field_validator("website_service_url")
    @classmethod
    def validate_website_service_origin(cls, url: AnyHttpUrl) -> AnyHttpUrl:
        if url.path != "/" or url.query or url.fragment or url.username or url.password:
            raise ValueError("WEBSITE_SERVICE_URL must be an HTTP origin")
        return url
