"""Dual transport layer for MCP server.

Provides SSE and Streamable HTTP transports mounted on a Starlette app.
"""

from starlette.applications import Starlette
from starlette.routing import Mount

from mcp_server.server import mcp


def create_app() -> Starlette:
    return Starlette(
        routes=[
            Mount("/sse", app=mcp.sse_app()),
            Mount("/mcp", app=mcp.streamable_http_app()),
        ]
    )


app = create_app()
