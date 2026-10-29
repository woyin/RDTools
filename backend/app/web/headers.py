"""Response headers the reverse proxy used to add in front of the app."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


def _cache_control(path: str, content_type: str) -> str | None:
    """Caching policy for the SPA shell and its content-hashed assets."""

    if path.startswith("/assets/"):
        return "public, max-age=31536000, immutable"
    if path == "/version.json":
        return "no-store"
    if content_type.startswith("text/html"):
        return "no-cache"
    return None


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add the security and caching headers nginx used to serve."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        for name, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        cache = _cache_control(
            request.url.path, response.headers.get("content-type", "")
        )
        if cache is not None:
            response.headers.setdefault("cache-control", cache)
        return response
