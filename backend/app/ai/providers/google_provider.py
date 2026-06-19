"""Google AI (Gemini) provider using the Generative Language REST API.

Uses httpx (already a dependency) to call Google's REST API directly,
avoiding the need for an additional SDK dependency.

API reference: https://ai.google.dev/api/rest/v1beta/models/generateContent
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator

import httpx

from app.ai.providers.base import AIProvider
from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.google")

_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


def _contents_from_messages(messages: list[dict[str, str]]) -> tuple[str, list[dict]]:
    """Convert OpenAI-style messages to Gemini format.

    Returns (system_instruction, contents).
    """
    system_parts: list[str] = []
    contents: list[dict] = []
    for msg in messages:
        role = msg.get("role", "user")
        text = msg.get("content", "")
        if role == "system":
            system_parts.append(text)
        else:
            gemini_role = "user" if role == "user" else "model"
            contents.append({
                "role": gemini_role,
                "parts": [{"text": text}],
            })
    return "\n".join(system_parts), contents


class GoogleAIProvider(AIProvider):
    """Google Gemini provider via REST API.

    Requires ``settings.ai.providers.google.api_key`` to be set.
    """

    def __init__(self) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.google
        self._api_key = provider_cfg.api_key
        self.model = provider_cfg.model

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        """Send messages and return the assistant's response text."""
        system_instruction, contents = _contents_from_messages(messages)
        model = kwargs.get("model", self.model)

        body: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": kwargs.get("temperature", 0.7),
                "maxOutputTokens": kwargs.get("max_tokens", 4096),
            },
        }
        if system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        url = f"{_BASE_URL}/models/{model}:generateContent?key={self._api_key}"

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                resp = await client.post(url, json=body)
                resp.raise_for_status()
            data = resp.json()
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="chat_completion", status="success",
            )
            candidates = data.get("candidates", [])
            if not candidates:
                return ""
            parts = candidates[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts)
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="chat_completion", status="error",
            )
            logger.error("Google AI chat_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="google", operation="chat_completion",
            )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        """Stream the assistant's response text chunk by chunk via SSE."""
        system_instruction, contents = _contents_from_messages(messages)
        model = kwargs.get("model", self.model)

        body: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": kwargs.get("temperature", 0.7),
                "maxOutputTokens": kwargs.get("max_tokens", 4096),
            },
        }
        if system_instruction:
            body["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        url = f"{_BASE_URL}/models/{model}:streamGenerateContent?key={self._api_key}&alt=sse"

        t0 = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream("POST", url, json=body) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        payload = line[6:]
                        if not payload or payload == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(payload)
                        except (json.JSONDecodeError, ValueError):
                            continue
                        candidates = chunk.get("candidates", [])
                        if not candidates:
                            continue
                        parts = candidates[0].get("content", {}).get("parts", [])
                        for part in parts:
                            text = part.get("text", "")
                            if text:
                                yield text
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="stream_completion", status="success",
            )
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="stream_completion", status="error",
            )
            logger.error("Google AI stream_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="google", operation="stream_completion",
            )
