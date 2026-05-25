"""Dual transport layer for MCP server.

Provides SSE and Streamable HTTP transports mounted on a Starlette app.
"""

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount

from mcp_server.auth import authenticate_request
from mcp_server.config import get_mcp_settings
from mcp_server.server import mcp
from mcp_server.session import get_db_session, set_current_user


class AuthMiddleware(BaseHTTPMiddleware):
    """Authenticate MCP HTTP requests when auth is enabled."""

    async def dispatch(self, request: Request, call_next) -> Response:
        settings = get_mcp_settings()
        set_current_user(None)
        if not settings.mcp.auth.require_auth:
            return await call_next(request)

        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        async with get_db_session() as db:
            user, _scopes = await authenticate_request(db, token)

        if user is None:
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

        set_current_user(user)
        try:
            return await call_next(request)
        finally:
            set_current_user(None)


def create_app() -> Starlette:
    return Starlette(
        middleware=[Middleware(AuthMiddleware)],
        routes=[
            Mount("/sse", app=mcp.sse_app()),
            Mount("/mcp", app=mcp.streamable_http_app()),
        ]
    )


app = create_app()
