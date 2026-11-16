"""Rate limiting middleware for FastAPI.

Applies rate limits based on endpoint path patterns.
Automatically disabled during test execution.
"""

from __future__ import annotations

import os
import re

from fastapi import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.rate_limiter import RATE_LIMITS, rate_limiter

# Map URL path patterns to rate limit profiles
PATH_PATTERNS = [
    (re.compile(r"^/api/v1/auth/login$"), "auth_login"),
    (re.compile(r"^/api/v1/auth/register$"), "auth_register"),
    (re.compile(r"^/api/v1/auth/password$"), "auth_password_change"),
    (re.compile(r"^/api/v1/ai/"), "ai_requests"),
    (re.compile(r"^/api/v1/search"), "search"),
    (re.compile(r"^/api/v1/integrations/webhooks/"), "webhook"),
]


def _is_rate_limiting_enabled() -> bool:
    """Check if rate limiting is enabled. Disabled during tests."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if os.environ.get("RDTOOLS_DISABLE_RATE_LIMITING", "").lower() in ("1", "true", "yes"):
        return False
    return True


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Middleware that applies rate limiting to API endpoints."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not _is_rate_limiting_enabled():
            return await call_next(request)

        # Only rate-limit API endpoints
        if not request.url.path.startswith("/api/"):
            return await call_next(request)

        # Skip health checks and metrics
        if request.url.path in ("/health", "/health/liveness", "/health/readiness", "/metrics"):
            return await call_next(request)

        # Find matching rate limit profile
        endpoint_name = "api_default"
        for pattern, name in PATH_PATTERNS:
            if pattern.search(request.url.path):
                endpoint_name = name
                break

        # Apply rate limit. The limiter signals "too many requests" with an
        # HTTPException, but this middleware runs outside FastAPI's exception
        # handlers, so an escaping exception became a plain-text 500. Build
        # the documented 429 response here instead.
        config = RATE_LIMITS.get(endpoint_name, RATE_LIMITS["api_default"])
        try:
            rate_limiter.check(
                request,
                max_requests=config["max_requests"],
                window_seconds=config["window_seconds"],
                scope=config["scope"],
                endpoint=endpoint_name,
            )
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=exc.headers,
            )

        return await call_next(request)
