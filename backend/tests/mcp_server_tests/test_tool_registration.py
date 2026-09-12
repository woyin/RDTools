"""Tests for MCP tool auto-registration."""

import pytest


@pytest.mark.asyncio
async def test_importing_tools_registers_all_tool_modules():
    import mcp_server.tools  # noqa: F401
    from mcp_server.server import mcp

    tools = await mcp.list_tools()

    assert len(tools) >= 60


@pytest.mark.asyncio
async def test_every_registered_tool_declares_a_policy():
    """A19: 新增工具未声明策略即注册测试失败——无未登记的放行入口。"""
    import mcp_server.tools  # noqa: F401
    from mcp_server.server import mcp
    from mcp_server.tool_policy import get_policy

    tools = await mcp.list_tools()
    missing = [tool.name for tool in tools if get_policy(tool.name) is None]
    assert missing == []
