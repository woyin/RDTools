"""Anthropic AI provider using the Anthropic SDK."""

import time
from collections.abc import AsyncGenerator

from anthropic import AsyncAnthropic

from app.ai.providers.base import AIProvider
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.anthropic")
from app.core.config import get_settings


class AnthropicProvider(AIProvider):
    def __init__(self) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.anthropic
        self.client = AsyncAnthropic(
            api_key=provider_cfg.api_key,
            base_url=provider_cfg.api_base or None,
        )
        self.model = provider_cfg.model

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        system_content = ""
        chat_messages = []
        for msg in messages:
            if msg["role"] == "system":
                system_content += msg["content"] + "\n"
            else:
                chat_messages.append(msg)

        t0 = time.perf_counter()
        try:
            response = await self.client.messages.create(
                model=kwargs.get("model", self.model),
                max_tokens=kwargs.get("max_tokens", 4096),
                system=system_content.strip() if system_content else None,
                messages=chat_messages,
                temperature=kwargs.get("temperature", 0.7),
            )
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="chat_completion", status="success",
            )
            if hasattr(response, "usage") and response.usage:
                metrics_collector.ai_tokens_total.inc(
                    response.usage.input_tokens, provider="anthropic", type="prompt",
                )
                metrics_collector.ai_tokens_total.inc(
                    response.usage.output_tokens, provider="anthropic", type="completion",
                )
            return response.content[0].text if response.content else ""
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="chat_completion", status="error",
            )
            logger.error("Anthropic chat_completion failed: %s", exc)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="anthropic", operation="chat_completion",
            )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        system_content = ""
        chat_messages = []
        for msg in messages:
            if msg["role"] == "system":
                system_content += msg["content"] + "\n"
            else:
                chat_messages.append(msg)

        t0 = time.perf_counter()
        try:
            async with self.client.messages.stream(
                model=kwargs.get("model", self.model),
                max_tokens=kwargs.get("max_tokens", 4096),
                system=system_content.strip() if system_content else None,
                messages=chat_messages,
                temperature=kwargs.get("temperature", 0.7),
            ) as stream:
                async for text in stream.text_stream:
                    yield text
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion", status="success",
            )
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="anthropic", operation="stream_completion", status="error",
            )
            logger.error("Anthropic stream_completion failed: %s", exc)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="anthropic", operation="stream_completion",
            )
