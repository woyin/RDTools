"""Anthropic AI provider using the Messages REST API.

Uses httpx (already a dependency) to call Anthropic's REST API directly,
avoiding the need for an additional SDK dependency.

API reference: https://docs.anthropic.com/en/api/messages
"""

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

logger = get_logger("app.ai.providers.anthropic")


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


def _chunk_text(line: str) -> str | None:
    """Extract the text delta from one SSE line; None when not a delta."""
    event = _decode_event(line)
    if event is None or event.get("type") != "content_block_delta":
        return None
    return event.get("delta", {}).get("text", "")


def _token_count(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _usage_fields(
    usage,
) -> tuple[int | None, int | None, int | None, int | None, tuple[tuple[str, int], ...]]:
    if not isinstance(usage, dict):
        return None, None, None, None, ()

    input_tokens = _token_count(usage.get("input_tokens"))
    cache_creation = _token_count(usage.get("cache_creation_input_tokens"))
    cache_read = _token_count(usage.get("cache_read_input_tokens"))
    output_tokens = _token_count(usage.get("output_tokens"))
    cache_creation_detail = usage.get("cache_creation")
    cache_5m = (
        _token_count(cache_creation_detail.get("ephemeral_5m_input_tokens"))
        if isinstance(cache_creation_detail, dict)
        else None
    )
    cache_1h = (
        _token_count(cache_creation_detail.get("ephemeral_1h_input_tokens"))
        if isinstance(cache_creation_detail, dict)
        else None
    )
    prompt_tokens = (
        input_tokens + cache_creation + cache_read
        if input_tokens is not None and cache_creation is not None and cache_read is not None
        else None
    )
    total_tokens = (
        prompt_tokens + output_tokens
        if prompt_tokens is not None and output_tokens is not None
        else None
    )
    details = tuple(sorted(
        (name, value)
        for name, value in (
            ("input_tokens", input_tokens),
            ("cache_creation_input_tokens", cache_creation),
            ("cache_creation_ephemeral_5m_input_tokens", cache_5m),
            ("cache_creation_ephemeral_1h_input_tokens", cache_1h),
            ("cache_read_input_tokens", cache_read),
        )
        if value is not None
    ))
    return prompt_tokens, output_tokens, total_tokens, cache_read, details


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


def _fold_stream_event(
    event: dict,
    *,
    model: str,
    request_id: str | None,
    usage_snapshot: dict,
    failed: bool,
) -> tuple[str, str | None, dict, bool]:
    """Fold one SSE event into the streaming call's bookkeeping."""
    event_type = event.get("type")
    event_usage = None
    if event_type == "message_start":
        message = event.get("message")
        if isinstance(message, dict):
            event_id = message.get("id")
            if isinstance(event_id, str):
                request_id = event_id
            served_model = message.get("model")
            if isinstance(served_model, str):
                model = served_model
            event_usage = message.get("usage")
    else:
        event_usage = event.get("usage")
    if isinstance(event_usage, dict):
        usage_snapshot.update(event_usage)
    if event_type == "error":
        failed = True
    return model, request_id, usage_snapshot, failed


class AnthropicProvider(AIProvider):
    """Anthropic Claude provider via REST API.

    Requires ``settings.ai.providers.anthropic.api_key`` to be set.
    """

    def __init__(self, *, usage_observer: AIUsageObserver | None = None) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.anthropic
        self._api_key = provider_cfg.api_key
        self._base_url = provider_cfg.api_base or "https://api.anthropic.com"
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
                prompt, provider="anthropic", type="prompt",
            )
        if completion is not None:
            metrics_collector.ai_tokens_total.inc(
                completion, provider="anthropic", type="completion",
            )
        await notify_usage_observer(
            self.usage_observer,
            AIUsageObservation(
                call_id=call_id,
                provider="anthropic",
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
        call_id = uuid4().hex
        data = None
        success = False
        failed = False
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
            content = data.get("content", [])
            result = content[0].get("text", "") if content else ""
            success = True
            return result
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="chat_completion", status="error",
            )
            logger.error("Anthropic chat_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            usage = data.get("usage") if isinstance(data, dict) else None
            response_model = data.get("model") if isinstance(data, dict) else None
            response_id = data.get("id") if isinstance(data, dict) else None
            await self._observe_usage(
                usage,
                model=response_model if isinstance(response_model, str) else model,
                call_id=call_id,
                status="success" if success else ("error" if failed else "incomplete"),
                started_at=t0,
                request_id=response_id if isinstance(response_id, str) else None,
            )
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
        call_id = uuid4().hex
        usage_snapshot: dict = {}
        request_id = None
        model = body["model"]
        completed = False
        failed = False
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
                        event = _decode_event(line)
                        if event is not None:
                            model, request_id, usage_snapshot, failed = _fold_stream_event(
                                event,
                                model=model,
                                request_id=request_id,
                                usage_snapshot=usage_snapshot,
                                failed=failed,
                            )
                        text = _chunk_text(line)
                        if text:
                            yield text
            completed = not failed
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion",
                status="error" if failed else "success",
            )
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion", status="error",
            )
            logger.error("Anthropic stream_completion failed: %s", exc, exc_info=True)
            raise
        finally:
            await self._observe_usage(
                usage_snapshot or None,
                model=model,
                call_id=call_id,
                status="success" if completed else ("error" if failed else "incomplete"),
                started_at=t0,
                request_id=request_id,
                streaming=True,
            )
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="anthropic", operation="stream_completion",
            )
