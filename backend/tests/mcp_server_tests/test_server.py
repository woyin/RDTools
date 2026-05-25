"""Tests for mcp_server.server module."""

from mcp_server.server import create_mcp_server


def test_create_mcp_server():
    server = create_mcp_server()
    assert server is not None
    assert server.name == "RDTools"
