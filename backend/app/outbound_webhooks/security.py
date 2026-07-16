"""Backward-compatible webhook URL validation."""

from app.core.outbound_http import validate_outbound_url as validate_webhook_url

__all__ = ["validate_webhook_url"]
