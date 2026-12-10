from typing import Literal

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from core_backend.auth import router as auth_router
from core_backend.config import Settings
from core_backend.errors import handle_http_error, handle_validation_error
from core_backend.ingestion import InvalidFields, handle_invalid_fields
from core_backend.ingestion import router as ingestion_router
from core_backend.middleware import (
    REQUEST_ID_HEADER,
    CoreCORSMiddleware,
    RequestContextMiddleware,
    SessionSecurityMiddleware,
    UnexpectedErrorMiddleware,
)


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(openapi_url=None, redirect_slashes=False)
    app.state.settings = settings
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(InvalidFields, handle_invalid_fields)
    app.add_middleware(SessionSecurityMiddleware)
    app.add_middleware(UnexpectedErrorMiddleware)
    app.add_middleware(
        CoreCORSMiddleware,
        allow_origins=[str(settings.frontend_url).removesuffix("/")],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(auth_router)
    app.include_router(ingestion_router)

    @app.get("/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
