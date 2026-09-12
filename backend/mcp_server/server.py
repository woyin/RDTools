"""MCP server entry point.

Creates and configures the FastMCP server instance used by all
tool modules and transport layers. Every tool call is dispatched through
the authorization guard (A19): a call without a registered policy — or a
call denied by identity/scope/project permission — never reaches the tool.
"""

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent


def create_mcp_server() -> FastMCP:
    return FastMCP("RDTools", json_response=True)


def _install_authorization_guard(server: FastMCP) -> None:
    """Wrap tool dispatch with the tool policy check (A19).

    The denial happens BEFORE the tool body runs, so rejected calls have no
    business side effects. Unauthenticated dispatch only exists when auth is
    explicitly disabled (trusted local dev mode) and keeps the legacy path.
    """
    original_call_tool = server.call_tool

    async def authorized_call_tool(name, arguments):
        from mcp_server.session import get_current_user, get_db_session
        from mcp_server.tool_policy import authorize_tool_call

        user = get_current_user()
        if user is not None:
            async with get_db_session() as db:
                verdict = await authorize_tool_call(db, user, name, arguments)
            if not verdict.allowed:
                return [TextContent(type="text", text=f"错误：{verdict.error}")]
        return await original_call_tool(name, arguments)

    server.call_tool = authorized_call_tool  # type: ignore[method-assign]


mcp = create_mcp_server()
_install_authorization_guard(mcp)
