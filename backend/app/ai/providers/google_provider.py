"""Google AI (Gemini) provider using the Generative Language REST API.

Uses httpx (already a dependency) to call Google's REST API directly,
avoiding the need for an additional SDK dependency.

API reference: https://ai.google.dev/api/rest/v1beta/models/generateContent
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator
from typing import Literal
from uuid import uuid4

import httpx

from app.ai.providers.base import (
    AIProvider,
    AIUsageObservation,
    AIUsageObserver,
    notify_usage_observer,
    with_usage_status,
)
from app.core.config import get_settings
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.google")


def _decode_event(line: str) -> dict | None:
    if not line.startswith("data: "):
        return None
    payload = line[6:]
    if not payload or payload == "[DONE]":
        return None
    try:
        event = json.loads(payload)
    except (json.JSONDecodeError, ValueError):
        return None
    return event if isinstance(event, dict) else None


def _chunk_texts(line: str) -> list[str]:
    """Extract text parts from one SSE line; empty when not a content chunk."""
    chunk = _decode_event(line)
    if chunk is None:
        return []
    candidates = chunk.get("candidates", [])
    if not candidates:
        return []
    parts = candidates[0].get("content", {}).get("parts", [])
    return [part.get("text", "") for part in parts if part.get("text")]


def _token_count(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _usage_fields(
    usage,
) -> tuple[int | None, int | None, int | None, int | None, tuple[tuple[str, int | str], ...]]:
    if not isinstance(usage, dict):
        return None, None, None, None, ()

    prompt_tokens = _token_count(usage.get("promptTokenCount"))
    cached_tokens = _token_count(usage.get("cachedContentTokenCount"))
    completion_tokens = _token_count(usage.get("candidatesTokenCount"))
    total_tokens = _token_count(usage.get("totalTokenCount"))
    details: list[tuple[str, int | str]] = []
    for key in ("thoughtsTokenCount", "toolUsePromptTokenCount"):
        count = _token_count(usage.get(key))
        if count is not None:
            details.append((key, count))
    service_tier = usage.get("serviceTier")
    if isinstance(service_tier, str):
        details.append(("serviceTier", service_tier))

    for field in (
        "promptTokensDetails",
        "cacheTokensDetails",
        "candidatesTokensDetails",
        "toolUsePromptTokensDetails",
    ):
        entries = usage.get(field)
        if not isinstance(entries, list):
            continue
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            count = _token_count(entry.get("tokenCount"))
            modality = entry.get("modality")
            if count is None:
                continue
            suffix = modality if isinstance(modality, str) else str(index)
            details.append((f"{field}[{index}].{suffix}", count))

    return prompt_tokens, completion_tokens, total_tokens, cached_tokens, tuple(sorted(details))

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

    def __init__(self, *, usage_observer: AIUsageObserver | None = None) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.google
        self._api_key = provider_cfg.api_key
        self.model = provider_cfg.model
        self.usage_observer = usage_observer

    async def _observe_usage(
        self,
        usage,
        *,
        model: str,
        call_id: str,
        status: Literal["success", "error", "incomplete"],
        started_at: float,
        request_id: str | None = None,
        streaming: bool = False,
    ) -> None:
        prompt, completion, total, cached, details = _usage_fields(usage)
        if prompt is not None:
            metrics_collector.ai_tokens_total.inc(
                prompt, provider="google", type="prompt",
            )
        if completion is not None:
            metrics_collector.ai_tokens_total.inc(
                completion, provider="google", type="completion",
            )
        await notify_usage_observer(
            self.usage_observer,
            AIUsageObservation(
                call_id=call_id,
                provider="google",
                model=model,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=total,
                cached_tokens=cached,
                status=status,
                latency_ms=max(0, int((time.perf_counter() - started_at) * 1000)),
                request_id=request_id,
                provider_details=(
                    with_usage_status(
                        details,
                        reported=any(
                            value is not None
                            for value in (prompt, completion, total, cached)
                        ),
                    )
                    if streaming
                    else details
                ),
            ),
            logger=logger,
        )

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
        call_id = uuid4().hex
        data = None
        succeeded = False
        failed = False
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
                succeeded = True
                return ""
            parts = candidates[0].get("content", {}).get("parts", [])
            result = "".join(p.get("text", "") for p in parts)
            succeeded = True
            return result
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="chat_completion", status="error",
            )
            logger.error("Google AI chat_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            usage = data.get("usageMetadata") if isinstance(data, dict) else None
            response_id = data.get("responseId") if isinstance(data, dict) else None
            response_model = data.get("modelVersion") if isinstance(data, dict) else None
            await self._observe_usage(
                usage,
                model=response_model if isinstance(response_model, str) else model,
                call_id=call_id,
                status="success" if succeeded else ("error" if failed else "incomplete"),
                started_at=t0,
                request_id=response_id if isinstance(response_id, str) else None,
            )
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
        call_id = uuid4().hex
        usage_snapshot: dict = {}
        request_id = None
        served_model = model
        completed = False
        failed = False
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream("POST", url, json=body) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        event = _decode_event(line)
                        if event is not None:
                            usage = event.get("usageMetadata")
                            if isinstance(usage, dict):
                                usage_snapshot.update(usage)
                            response_id = event.get("responseId")
                            if isinstance(response_id, str):
                                request_id = response_id
                            response_model = event.get("modelVersion")
                            if isinstance(response_model, str):
                                served_model = response_model
                        for text in _chunk_texts(line):
                            yield text
            completed = True
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="stream_completion", status="success",
            )
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="google", operation="stream_completion", status="error",
            )
            logger.error("Google AI stream_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            await self._observe_usage(
                usage_snapshot or None,
                model=served_model,
                call_id=call_id,
                status="success" if completed else ("error" if failed else "incomplete"),
                started_at=t0,
                request_id=request_id,
                streaming=True,
            )
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="google", operation="stream_completion",
            )
