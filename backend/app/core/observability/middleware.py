"""ASGI middleware for observability.

Provides:
- RequestIDMiddleware: generates or propagates request IDs via context vars
- RequestTimingMiddleware: measures and logs request duration
- ExceptionTrackingMiddleware: catches unhandled exceptions with structured errors
"""

from __future__ import annotations

import time
import traceback
import uuid
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.observability.logging import (
    RequestContext,
    get_logger,
    get_request_id,
    set_user_id,
)
from app.core.config import get_settings
from app.core.observability.metrics import metrics_collector


logger = get_logger(__name__)

# Header names
REQUEST_ID_HEADER = "X-Request-ID"
CORRELATION_ID_HEADER = "X-Correlation-ID"
TIMING_HEADER = "X-Response-Time"


def _normalize_endpoint(request: Request) -> str:
    """Extract a normalized endpoint path for metrics labeling.

    Uses the route pattern if available (e.g., '/api/v1/projects/{project_id}'),
    otherwise falls back to the actual path.
    """
    route = request.scope.get("route")
    if route and hasattr(route, "path"):
        return route.path
    return request.url.path


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Assigns a unique request ID to each request.

    If the incoming request contains an X-Request-ID header, that value is
    reused; otherwise a new UUID is generated. The ID is stored in a context
    var and echoed in the response headers.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Check for existing request ID from upstream proxy
        request_id = request.headers.get(REQUEST_ID_HEADER)
        if not request_id:
            request_id = uuid.uuid4().hex

        correlation_id = request.headers.get(CORRELATION_ID_HEADER)

        with RequestContext(
            request_id=request_id,
            correlation_id=correlation_id,
        ):
            response = await call_next(request)

            # Echo request ID in response headers
            response.headers[REQUEST_ID_HEADER] = request_id
            if correlation_id:
                response.headers[CORRELATION_ID_HEADER] = correlation_id

            return response


class RequestTimingMiddleware(BaseHTTPMiddleware):
    """Measures request duration and records metrics.

    Logs request completion with timing information and records:
    - http_requests_total counter
    - http_request_duration_seconds histogram
    - http_errors_total counter for 4xx/5xx responses
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start_time = time.perf_counter()
        method = request.method

        # Increment active connections
        metrics_collector.active_connections.inc()

        try:
            response = await call_next(request)
        except Exception:
            # Re-raise after decrementing active connections
            metrics_collector.active_connections.dec()
            raise

        duration = time.perf_counter() - start_time
        status_code = response.status_code

        # Normalize endpoint for metrics (do this after response to get route info)
        endpoint = _normalize_endpoint(request)

        # Record metrics
        metrics_collector.http_requests_total.inc(
            method=method,
            endpoint=endpoint,
            status=str(status_code),
        )
        metrics_collector.http_request_duration_seconds.observe(
            duration,
            method=method,
            endpoint=endpoint,
        )

        # Track errors
        if status_code >= 400:
            metrics_collector.http_errors_total.inc(
                method=method,
                endpoint=endpoint,
                status=str(status_code),
            )

        # Add timing header
        response.headers[TIMING_HEADER] = f"{duration:.4f}"

        # Log request completion
        log_level = "info"
        if status_code >= 500:
            log_level = "error"
        elif status_code >= 400:
            log_level = "warning"

        log_fn = getattr(logger, log_level)
        log_fn(
            "HTTP %s %s completed with status %d in %.3fs",
            method,
            endpoint,
            status_code,
            duration,
            extra={
                "method": method,
                "endpoint": endpoint,
                "status_code": status_code,
                "duration_seconds": duration,
                "request_id": get_request_id(),
            },
        )

        metrics_collector.active_connections.dec()

        return response


class ExceptionTrackingMiddleware(BaseHTTPMiddleware):
    """Catches unhandled exceptions and returns structured JSON error responses.

    Records unhandled exceptions to metrics and logs them with full tracebacks.
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            return await call_next(request)
        except Exception as exc:
            # Record exception metrics
            exception_type = type(exc).__name__
            metrics_collector.unhandled_exceptions_total.inc(
                exception_type=exception_type,
            )

            # Log with full traceback
            logger.error(
                "Unhandled exception in %s %s: %s",
                request.method,
                request.url.path,
                exc,
                exc_info=True,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "exception_type": exception_type,
                    "request_id": get_request_id(),
                },
            )

            # Return structured error response — hide details in production
            is_prod = get_settings().app.is_production
            body = {
                "error": "Internal server error",
                "message": "An unexpected error occurred" if is_prod else (str(exc) or "An unexpected error occurred"),
                "request_id": get_request_id(),
            }
            if not is_prod:
                body["type"] = exception_type
            return JSONResponse(status_code=500, content=body)


class UserContextMiddleware(BaseHTTPMiddleware):
    """Extracts user information from authenticated requests and sets context."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Try to extract user from request state (set by auth middleware)
        user = getattr(request.state, "user", None)
        if user:
            user_id = str(getattr(user, "id", ""))
            if user_id:
                set_user_id(user_id)

        return await call_next(request)
