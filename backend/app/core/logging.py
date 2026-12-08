"""Basic structured-ish logging plus a request log middleware.

Request bodies, headers, cookies and tokens are never logged.
"""

import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

request_logger = logging.getLogger("app.request")


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level.upper(),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        force=True,
    )
    # pymongo is very chatty at DEBUG
    logging.getLogger("pymongo").setLevel(logging.WARNING)


def mask_email(email: str) -> str:
    """'radha@example.com' -> 'r***@example.com' (for logs only)."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


class RequestLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            duration_ms = (time.perf_counter() - start) * 1000
            request_logger.error(
                "%s %s -> 500 (%.1f ms) rid=%s", request.method, request.url.path, duration_ms, request_id
            )
            raise
        duration_ms = (time.perf_counter() - start) * 1000
        request_logger.info(
            "%s %s -> %s (%.1f ms) rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        response.headers["X-Request-ID"] = request_id
        return response
