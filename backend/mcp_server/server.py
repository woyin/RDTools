"""MCP server entry point.

Creates and configures the FastMCP server instance used by all
tool modules and transport layers.
"""

from mcp.server.fastmcp import FastMCP


def create_mcp_server() -> FastMCP:
    return FastMCP("RDTools", json_response=True)


mcp = create_mcp_server()
