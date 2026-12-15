import hmac
import logging
from datetime import UTC, datetime
from uuid import uuid4

from proofolio_contracts.models import ErrorCode
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core_backend.auth import _utc, db_session, session_hash
from core_backend.db_models import SessionRecord
from core_backend.errors import error_response
from core_backend.logging import log_context, request_id
from core_backend.metrics import HTTP_REQUESTS, SERVICE

logger = logging.getLogger(__name__)
REQUEST_ID_HEADER = "X-Request-Id"


class SessionSecurityMiddleware:
    """Apply CSRF validation uniformly to current and future browser mutations."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in {
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        }:
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if not (path.startswith("/api/") or path == "/auth/logout"):
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        response = await run_in_threadpool(_csrf_error, request)
        if response is not None:
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _csrf_error(request: Request) -> Response | None:
    raw = request.cookies.get("pf_session")
    with db_session(request) as db:
        record = db.get(SessionRecord, session_hash(raw)) if raw else None
        if record is None or _utc(record.expires_at) <= datetime.now(UTC):
            response = error_response(
                401, ErrorCode.UNAUTHENTICATED, "Sign in required."
            )
        elif not hmac.compare_digest(
            request.headers.get("X-CSRF-Token", ""), record.csrf_token
        ):
            response = error_response(
                403, ErrorCode.CSRF_INVALID, "Invalid CSRF token."
            )
        else:
            response = None
    return response


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        supplied_id = Headers(scope=scope).get(REQUEST_ID_HEADER, "")
        if supplied_id.strip() and supplied_id.isascii() and supplied_id.isprintable():
            current_id = supplied_id
        else:
            current_id = str(uuid4())
        token = request_id.set(current_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = current_id
                status = message["status"]
                # Routing has filled in the route and its path parameters.
                route = getattr(scope.get("route"), "path", "unmatched")
                params = scope.get("path_params", {})
                state = scope.get("state", {})
                HTTP_REQUESTS.labels(SERVICE, scope["method"], route, status).inc()
                with log_context(
                    jobId=params.get("job_id") or state.get("job_id"),
                    websiteId=params.get("websiteId"),
                ):
                    logger.info(
                        "HTTP response started",
                        extra={"event": "http.response", "statusCode": status},
                    )
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            request_id.reset(token)


class CoreCORSMiddleware(CORSMiddleware):
    def preflight_response(self, request_headers: Headers) -> Response:
        response = super().preflight_response(request_headers)
        if response.status_code != 400:
            return response
        headers = dict(response.headers)
        headers.pop("content-type", None)
        headers.pop("content-length", None)
        return error_response(
            400, ErrorCode.BAD_REQUEST, "CORS preflight denied.", headers
        )


class UnexpectedErrorMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        response_started = False

        async def track_response(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, track_response)
        except Exception:
            logger.error(
                "Unhandled HTTP request error",
                extra={"event": "http.error", "errorCode": ErrorCode.INTERNAL_ERROR},
            )
            if response_started:
                raise
            response = error_response(
                500, ErrorCode.INTERNAL_ERROR, "Internal server error."
            )
            await response(scope, receive, send)
