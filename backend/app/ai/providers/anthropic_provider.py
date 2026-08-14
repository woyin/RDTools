"""Anthropic AI provider using the Messages REST API.

Uses httpx (already a dependency) to call Anthropic's REST API directly,
avoiding the need for an additional SDK dependency.

API reference: https://docs.anthropic.com/en/api/messages
"""

import json
import time
from collections.abc import AsyncGenerator

import httpx

from app.ai.providers.base import AIProvider
from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.anthropic")


def _chunk_text(line: str) -> str | None:
    """Extract the text delta from one SSE line; None when not a delta."""
    if not line.startswith("data: "):
        return None
    payload = line[6:]
    if not payload or payload == "[DONE]":
        return None
    try:
        chunk = json.loads(payload)
    except (json.JSONDecodeError, ValueError):
        return None
    if chunk.get("type") != "content_block_delta":
        return None
    return chunk.get("delta", {}).get("text", "")


def _split_messages(
    messages: list[dict[str, str]],
) -> tuple[str, list[dict[str, str]]]:
    """Separate system content from the chat messages."""
    system_content = ""
    chat_messages = []
    for msg in messages:
        if msg["role"] == "system":
            system_content += msg["content"] + "\n"
        else:
            chat_messages.append(msg)
    return system_content, chat_messages


class AnthropicProvider(AIProvider):
    """Anthropic Claude provider via REST API.

    Requires ``settings.ai.providers.anthropic.api_key`` to be set.
    """

    def __init__(self) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.anthropic
        self._api_key = provider_cfg.api_key
        self._base_url = provider_cfg.api_base or "https://api.anthropic.com"
        self.model = provider_cfg.model

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        """Send messages and return the assistant's response text."""
        system_content = ""
        chat_messages = []
        for msg in messages:
            if msg["role"] == "system":
                system_content += msg["content"] + "\n"
            else:
                chat_messages.append(msg)

        model = kwargs.get("model", self.model)
        body: dict = {
            "model": model,
            "max_tokens": kwargs.get("max_tokens", 4096),
            "messages": chat_messages,
            "temperature": kwargs.get("temperature", 0.7),
        }
        if system_content.strip():
            body["system"] = system_content.strip()

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(
                    f"{self._base_url}/v1/messages",
                    json=body,
                    headers=self._headers(),
                )
                resp.raise_for_status()
            data = resp.json()
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="chat_completion", status="success",
            )
            usage = data.get("usage", {})
            if usage:
                metrics_collector.ai_tokens_total.inc(
                    usage.get("input_tokens", 0), provider="anthropic", type="prompt",
                )
                metrics_collector.ai_tokens_total.inc(
                    usage.get("output_tokens", 0), provider="anthropic", type="completion",
                )
            content = data.get("content", [])
            return content[0].get("text", "") if content else ""
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="chat_completion", status="error",
            )
            logger.error("Anthropic chat_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="anthropic", operation="chat_completion",
            )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        """Stream the assistant's response text chunk by chunk via SSE."""
        system_content, chat_messages = _split_messages(messages)

        body: dict = {
            "model": kwargs.get("model", self.model),
            "max_tokens": kwargs.get("max_tokens", 4096),
            "messages": chat_messages,
            "temperature": kwargs.get("temperature", 0.7),
            "stream": True,
        }
        if system_content.strip():
            body["system"] = system_content.strip()

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/v1/messages",
                    json=body,
                    headers=self._headers(),
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        text = _chunk_text(line)
                        if text:
                            yield text
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion", status="success",
            )
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion", status="error",
            )
            logger.error("Anthropic stream_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="anthropic", operation="stream_completion",
            )
