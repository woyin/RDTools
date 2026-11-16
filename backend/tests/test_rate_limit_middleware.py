"""Rate-limited requests must answer 429, not an unhandled 500.

The limiter raises HTTPException inside BaseHTTPMiddleware.dispatch, where
Starlette's exception handlers no longer see it; the client used to get a 500
with a plain-text body instead of the documented 429.
"""

import httpx
import pytest
from fastapi import FastAPI

from app.core import rate_limit_middleware as middleware_module
from app.core.rate_limit_middleware import RateLimitMiddleware
from app.core.rate_limiter import RATE_LIMITS, rate_limiter


@pytest.fixture
def limited_app(monkeypatch):
    """Tiny app over the real middleware with a one-request budget."""
    monkeypatch.setattr(middleware_module, "_is_rate_limiting_enabled", lambda: True)
    monkeypatch.setitem(
        RATE_LIMITS, "api_default", {"max_requests": 1, "window_seconds": 60, "scope": "ip"}
    )
    rate_limiter._buckets.clear()
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware)

    @app.get("/api/v1/projects")
    async def projects():  # pragma: no cover - trivial route body
        return {"ok": True}

    return app


@pytest.mark.asyncio
async def test_exceeded_rate_limit_answers_429_with_headers(limited_app):
    transport = httpx.ASGITransport(app=limited_app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = await client.get("/api/v1/projects")
        second = await client.get("/api/v1/projects")

    assert first.status_code == 200, first.text
    assert second.status_code == 429, (second.status_code, second.text)
    assert second.headers["content-type"].startswith("application/json")
    assert second.json() == {"detail": "请求过于频繁，请稍后再试"}
    assert second.headers["Retry-After"].isdigit()
    assert second.headers["X-RateLimit-Limit"] == "1"
    assert second.headers["X-RateLimit-Remaining"] == "0"
    assert second.headers["X-RateLimit-Reset"].isdigit()
