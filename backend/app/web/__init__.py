"""Serve the built SPA and its proxy-era response headers from the API."""

from app.web.headers import SecurityHeadersMiddleware
from app.web.spa import mount_spa, static_directory

__all__ = ["SecurityHeadersMiddleware", "mount_spa", "static_directory"]
