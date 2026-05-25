"""Startup entry point for the RDTools MCP server."""

from __future__ import annotations

import uvicorn
import argparse

import mcp_server.tools  # noqa: F401
from mcp_server.config import get_mcp_settings
from mcp_server.transports import app


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(description="Run the RDTools MCP server")


def main(argv: list[str] | None = None) -> int:
    build_parser().parse_args(argv)
    settings = get_mcp_settings()
    if not settings.mcp.enabled:
        print("MCP server is disabled.")
        return 1

    uvicorn.run(app, host=settings.mcp.host, port=settings.mcp.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
