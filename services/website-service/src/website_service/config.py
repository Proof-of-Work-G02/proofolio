from proofolio_db.config import DatabaseSettings
from pydantic import AnyHttpUrl, Field, SecretStr


class Settings(DatabaseSettings):
    internal_service_secret: SecretStr = Field(min_length=1)
    log_level: str = "INFO"
    website_service_port: int = Field(default=8001, ge=1, le=65535)
    # Prometheus metrics on their own port (BE-23). Unset: no metrics endpoint.
    website_metrics_port: int | None = Field(default=None, ge=1, le=65535)
    aws_region: str = "eu-central-1"
    aws_endpoint_url_sqs: AnyHttpUrl | None = None
    sqs_queue_url_website_generation: AnyHttpUrl
    sqs_dlq_url_website_generation: AnyHttpUrl
    sqs_queue_url_website_publishing: AnyHttpUrl
    sqs_queue_url_processing_results: AnyHttpUrl

    # Publisher (BE-21). The publisher runs only when a render worker, the bucket
    # and the public domain are configured.
    aws_endpoint_url_s3: AnyHttpUrl | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: SecretStr | None = None
    s3_bucket_published_websites: str | None = None
    # Sites are served at https://<slug>.<public_site_domain>.
    public_site_domain: str | None = None
    # Local Docker Compose: HTTP with the BE-10 HMAC scheme.
    render_worker_url: AnyHttpUrl | None = None
    # AWS: Lambda function name or ARN; takes precedence over render_worker_url.
    render_worker_lambda_function: str | None = None
    # Comma-separated renderer versions the publisher accepts (X-Renderer-Version).
    renderer_allowed_versions: str = ""

    @property
    def allowed_renderer_versions(self) -> tuple[str, ...]:
        return tuple(v.strip() for v in self.renderer_allowed_versions.split(",") if v.strip())
