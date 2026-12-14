import uvicorn
from proofolio_worker.logging import configure_logging

from website_service.config import Settings
from website_service.main import create_app


def main() -> None:
    settings = Settings()
    configure_logging("website-service", settings.log_level)
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",
        port=settings.website_service_port,
        log_config=None,
        access_log=False,
    )


if __name__ == "__main__":
    main()
