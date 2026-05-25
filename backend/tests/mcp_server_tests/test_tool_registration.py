"""Tests for MCP tool auto-registration."""

import pytest


@pytest.mark.asyncio
async def test_importing_tools_registers_all_tool_modules():
    import mcp_server.tools  # noqa: F401
    from mcp_server.server import mcp

    tools = await mcp.list_tools()

    assert len(tools) >= 60
