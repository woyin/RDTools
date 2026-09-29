"""User-visible AI availability status (JR-A02).

Pure computation over settings — no secrets ever leave this module: only a
host name and boolean availability flags are reported. The status powers
``GET /api/v1/ai/status`` and the router-wide 503 guard.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from app.core.config import Settings, get_settings


class AiNotConfiguredError(Exception):
    """Raised by the router guard when AI is requested but not configured.

    Translated to HTTP 503 ``ai_not_configured`` by the app exception handler.
    """


# Providers whose config carries an API key credential.
_KEYED_PROVIDERS = ("openai", "anthropic", "google")

# Only OpenAIProvider implements AIProvider.embedding today.
_EMBEDDING_PROVIDERS = ("openai",)


def ai_status(settings: Settings | None = None) -> dict[str, Any]:
    """Compute the AI availability status without exposing any secret."""
    s = settings or get_settings()
    provider_name = s.ai.default_provider
    provider_cfg = getattr(s.ai.providers, provider_name, None)
    api_key = (getattr(provider_cfg, "api_key", "") or "").strip()
    api_base = (getattr(provider_cfg, "api_base", "") or "").strip()
    model = (getattr(provider_cfg, "model", "") or "").strip()

    if s.ai.stub_responses:
        configured = True
    elif provider_name in _KEYED_PROVIDERS:
        configured = bool(api_key)
    elif provider_name == "local":
        # Local runtimes (e.g. Ollama) need no API key, only a reachable host.
        configured = bool(api_base)
    else:
        configured = False

    embedding_model = s.ai.embedding.model.strip()
    embedding_available = (
        configured
        and not s.ai.stub_responses
        and provider_name in _EMBEDDING_PROVIDERS
        and s.ai.embedding.enabled
        and bool(embedding_model)
    )
    api_host = urlsplit(api_base).netloc if api_base else ""

    return {
        "configured": configured,
        "provider": provider_name,
        "model": model,
        "api_host": api_host,
        "embedding": {
            "available": embedding_available,
            "mode": "semantic" if embedding_available else "keyword",
            "model": embedding_model if embedding_available else "",
        },
        "stub_responses": s.ai.stub_responses,
    }
