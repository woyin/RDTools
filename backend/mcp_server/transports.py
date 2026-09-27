"""Dual transport layer for MCP server.

Provides SSE and Streamable HTTP transports mounted on a Starlette app
with pure-ASGI auth middleware (avoids BaseHTTPMiddleware overhead).
"""

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount
import uuid

from app.core.execution_context import (
    ExecutionContext,
    reset_execution_context,
    set_execution_context,
)
from mcp_server.auth import authenticate_request
from mcp_server.config import get_mcp_settings
from mcp_server.server import mcp
from mcp_server.session import get_db_session, set_current_user


class AuthMiddleware:
    """Pure ASGI auth middleware — avoids BaseHTTPMiddleware body-copying overhead."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        settings = get_mcp_settings()
        if not settings.mcp.auth.require_auth:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        auth_header = headers.get(b"authorization", b"").decode("latin-1")
        if not auth_header.lower().startswith("bearer "):
            response = JSONResponse({"error": "Unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return

        token = auth_header[7:]
        async with get_db_session() as db:
            user, scopes = await authenticate_request(db, token)

        if user is None:
            response = JSONResponse({"error": "Unauthorized"}, status_code=401)
            await response(scope, receive, send)
            return

        set_current_user(user)
        context_token = set_execution_context(
            ExecutionContext.from_authentication(
                user,
                entrypoint="mcp",
                scopes=(
                    {
                        "projects": scopes.get("projects", []),
                        "entities": scopes.get("entities", []),
                    }
                    if scopes else None
                ),
                api_key_id=(
                    uuid.UUID(scopes["api_key_id"])
                    if scopes and scopes.get("api_key_id") else None
                ),
            )
        )
        try:
            await self.app(scope, receive, send)
        finally:
            set_current_user(None)
            reset_execution_context(context_token)


def create_app() -> Starlette:
    app = Starlette(
        routes=[
            Mount("/sse", app=mcp.sse_app()),
            Mount("/mcp", app=mcp.streamable_http_app()),
        ]
    )
    app.add_middleware(AuthMiddleware)
    return app


app = create_app()
