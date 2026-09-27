"""OpenAI-compatible AI provider."""

import time
from collections.abc import AsyncGenerator
from typing import cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam

from app.ai.providers.base import AIProvider
from app.core.config import OpenAIProviderConfig, get_settings
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.openai")


class OpenAIProvider(AIProvider):
    def __init__(
        self, config: OpenAIProviderConfig | None = None, *, client: AsyncOpenAI | None = None,
    ) -> None:
        provider_cfg = config if config is not None else get_settings().ai.providers.openai
        self.client = client if client is not None else AsyncOpenAI(
            api_key=provider_cfg.api_key,
            base_url=provider_cfg.api_base,
            timeout=120.0,
        )
        self.model = provider_cfg.model

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        t0 = time.perf_counter()
        try:
            response = await self.client.chat.completions.create(
                model=kwargs.get("model", self.model),
                messages=typed_messages,
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens", 4096),
                stream=False,
            )
            # CPA gateways can wrap a standard completion in {success, data}.
            # SDK extra fields preserve that envelope; validate before accepting
            # it, and never treat an explicit upstream failure as a completion.
            extra = response.model_extra or {}
            if extra.get("success") is False:
                raise ValueError("Upstream returned an unsuccessful completion")
            if not response.choices and isinstance(extra.get("data"), dict):
                response = ChatCompletion.model_validate(extra["data"])
            if not response.choices:
                raise ValueError("Upstream completion has no choices")
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="chat_completion", status="success",
            )
            result = response.choices[0].message.content or ""
            # Track token usage
            if hasattr(response, "usage") and response.usage:
                metrics_collector.ai_tokens_total.inc(
                    response.usage.prompt_tokens, provider="openai", type="prompt",
                )
                metrics_collector.ai_tokens_total.inc(
                    response.usage.completion_tokens, provider="openai", type="completion",
                )
            return result
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="chat_completion", status="error",
            )
            logger.error("OpenAI chat_completion failed (%s)", type(exc).__name__)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="chat_completion",
            )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        t0 = time.perf_counter()
        try:
            stream = await self.client.chat.completions.create(
                model=kwargs.get("model", self.model),
                messages=typed_messages,
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens", 4096),
                stream=True,
            )
            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="stream_completion", status="success",
            )
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="stream_completion", status="error",
            )
            logger.error("OpenAI stream_completion failed (%s)", type(exc).__name__)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="stream_completion",
            )

    async def embedding(self, text: str, **kwargs) -> list[float]:
        t0 = time.perf_counter()
        try:
            response = await self.client.embeddings.create(
                model=kwargs.get("model", "text-embedding-3-small"),
                input=text,
            )
            vec = response.data[0].embedding
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="embedding", status="success",
            )
            return vec
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="embedding", status="error",
            )
            logger.error("OpenAI embedding failed (%s)", type(exc).__name__)
            raise
        finally:
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="embedding",
            )
