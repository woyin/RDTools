"""Serve the built frontend bundle from the API process.

The production image ships the Vite build under `static/`, so one container
hosts both the SPA and the API. Source checkouts and tests have no build
directory, so the mount is skipped and the Vite dev server keeps serving the UI.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

# Paths that must keep returning the API's own responses instead of index.html.
_RESERVED_PREFIXES = (
    "/api/",
    "/health",
    "/healthz",
    "/metrics",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/mcp",
)


def _reserved(path: str) -> bool:
    return any(
        path == prefix.rstrip("/") or path.startswith(prefix)
        for prefix in _RESERVED_PREFIXES
    )


class SPAStaticFiles(StaticFiles):
    """Static files plus the client-route fallback the reverse proxy provided."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or scope["method"] not in ("GET", "HEAD"):
                raise
            if _reserved("/" + path):
                raise
            return await super().get_response("index.html", scope)


def static_directory() -> Path | None:
    """The built SPA directory, or None when no frontend build is present."""

    configured = os.environ.get("RDTOOLS_WEB_STATIC_DIR")
    candidates = [Path(configured)] if configured else []
    candidates.append(Path(__file__).resolve().parents[2] / "static")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def mount_spa(app: FastAPI) -> bool:
    """Mount the SPA at `/` when a build exists; report whether it did."""

    directory = static_directory()
    if directory is None:
        return False
    app.mount("/", SPAStaticFiles(directory=directory, html=True), name="spa")
    return True
