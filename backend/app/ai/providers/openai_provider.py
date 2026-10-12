"""OpenAI-compatible AI provider."""

import time
from collections.abc import AsyncGenerator
from typing import Any, Literal, cast
from uuid import uuid4

from fastapi import HTTPException
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionMessageParam

from app.ai.providers.base import (
    AIEmptyResponseError,
    AIProvider,
    AIUpstreamUnavailableError,
    AIUsageObservation,
    AIUsageObserver,
    notify_usage_observer,
    with_usage_status,
)
from app.core.config import OpenAIProviderConfig, get_settings
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.providers.openai")


def _field(value, name: str):
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _token_count(value) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _usage_fields(response) -> tuple[int | None, int | None, int | None, int | None]:
    usage = _field(response, "usage")
    if usage is None:
        extra = _field(response, "model_extra")
        wrapped = _field(extra, "data")
        usage = _field(wrapped, "usage")
    if usage is None:
        return None, None, None, None

    prompt_tokens = _token_count(_field(usage, "prompt_tokens"))
    completion_tokens = _token_count(_field(usage, "completion_tokens"))
    total_tokens = _token_count(_field(usage, "total_tokens"))
    prompt_details = _field(usage, "prompt_tokens_details")
    cached_tokens = _token_count(_field(prompt_details, "cached_tokens"))
    return prompt_tokens, completion_tokens, total_tokens, cached_tokens


def _request_id(response) -> str | None:
    value = _field(response, "id")
    return value if isinstance(value, str) else None


class OpenAIProvider(AIProvider):
    def __init__(
        self,
        config: OpenAIProviderConfig | None = None,
        *,
        client: AsyncOpenAI | None = None,
        usage_observer: AIUsageObserver | None = None,
    ) -> None:
        provider_cfg = config if config is not None else get_settings().ai.providers.openai
        self.client = client if client is not None else AsyncOpenAI(
            api_key=provider_cfg.api_key,
            base_url=provider_cfg.api_base,
            timeout=60.0,
        )
        self.model = provider_cfg.model
        self.usage_observer = usage_observer

    async def _observe_usage(
        self,
        response,
        *,
        model: str,
        call_id: str,
        status: Literal["success", "error", "incomplete"],
        started_at: float,
        request_id: str | None = None,
        streaming: bool = False,
    ) -> None:
        prompt, completion, total, cached = _usage_fields(response)
        if prompt is not None:
            metrics_collector.ai_tokens_total.inc(
                prompt, provider="openai", type="prompt",
            )
        if completion is not None:
            metrics_collector.ai_tokens_total.inc(
                completion, provider="openai", type="completion",
            )
        await notify_usage_observer(
            self.usage_observer,
            AIUsageObservation(
                call_id=call_id,
                provider="openai",
                model=model,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=total,
                cached_tokens=cached,
                status=status,
                latency_ms=max(0, int((time.perf_counter() - started_at) * 1000)),
                request_id=request_id or _request_id(response),
                provider_details=(
                    with_usage_status(
                        (), reported=any(
                            value is not None
                            for value in (prompt, completion, total, cached)
                        ),
                    )
                    if streaming
                    else ()
                ),
            ),
            logger=logger,
        )

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        t0 = time.perf_counter()
        call_id = uuid4().hex
        model = kwargs.get("model", self.model)
        structured_options: dict[str, Any] = {
            key: kwargs[key] for key in ("response_format",)
            if kwargs.get(key) is not None
        }
        # reasoning_effort bounds GLM reasoning for extraction workloads
        # (mirrors BaseAIService._structured_response_options). Other routed
        # models (e.g. deepseek via gateway aliases) turn it into reasoning
        # output that consumes max_tokens and empties/truncates the content,
        # so it must not be forwarded blindly.
        if kwargs.get("reasoning_effort") is not None and any(
            name in model for name in ("glm-5.3", "glm-5.2")
        ):
            structured_options["reasoning_effort"] = kwargs["reasoning_effort"]
        response = None
        truncated = False
        success = False
        failed = False
        try:
            response = await self.client.chat.completions.create(
                model=model,
                messages=typed_messages,
                temperature=kwargs.get("temperature", 0.7),
                max_tokens=kwargs.get("max_tokens", 4096),
                stream=False,
                **structured_options,
            )
            # CPA gateways can wrap a standard completion in {success, data}.
            # SDK extra fields preserve that envelope; validate before accepting
            # it, and never treat an explicit upstream failure as a completion.
            extra = response.model_extra or {}
            if extra.get("success") is False:
                raise AIUpstreamUnavailableError("upstream AI reported an unsuccessful completion")
            if not response.choices and isinstance(extra.get("data"), dict):
                response = ChatCompletion.model_validate(extra["data"])
            if not response.choices:
                raise AIEmptyResponseError("Upstream completion has no choices")
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="chat_completion", status="success",
            )
            if structured_options.get("response_format") and _field(response.choices[0], "finish_reason") == "length":
                truncated = True
                raise HTTPException(502, {"code": "ai_truncated_response", "message": "输出预算不足，未采用部分结果；原始输入保留。"})
            result = response.choices[0].message.content or ""
            if not result.strip():
                raise AIEmptyResponseError("Upstream completion has empty content")
            success = True
            return result
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="chat_completion", status="error",
            )
            logger.error("OpenAI chat_completion failed (%s)", type(exc).__name__)
            raise
        finally:
            await self._observe_usage(
                response,
                model=model,
                call_id=call_id,
                status="incomplete" if truncated else ("success" if success else ("error" if failed else "incomplete")),
                started_at=t0,
            )
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="chat_completion",
            )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        t0 = time.perf_counter()
        call_id = uuid4().hex
        model = kwargs.get("model", self.model)
        usage = None
        request_id = None
        completed = False
        failed = False
        try:
            stream_options = dict(kwargs.get("stream_options") or {})
            if self.usage_observer is not None:
                stream_options.setdefault("include_usage", True)
            create_kwargs = {
                "model": model,
                "messages": typed_messages,
                "temperature": kwargs.get("temperature", 0.7),
                "max_tokens": kwargs.get("max_tokens", 4096),
                "stream": True,
            }
            if stream_options:
                create_kwargs["stream_options"] = stream_options
            stream = await self.client.chat.completions.create(
                **create_kwargs,
            )
            async for chunk in stream:
                chunk_id = _request_id(chunk)
                if chunk_id is not None:
                    request_id = chunk_id
                chunk_usage = _field(chunk, "usage")
                if chunk_usage is not None:
                    usage = chunk
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
            completed = True
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="stream_completion", status="success",
            )
        except Exception as exc:
            failed = True
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="stream_completion", status="error",
            )
            logger.error("OpenAI stream_completion failed (%s)", type(exc).__name__)
            raise
        finally:
            await self._observe_usage(
                usage,
                model=model,
                call_id=call_id,
                status="success" if completed else ("error" if failed else "incomplete"),
                started_at=t0,
                request_id=request_id,
                streaming=True,
            )
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="stream_completion",
            )

    async def embedding(self, text: str, **kwargs) -> list[float]:
        t0 = time.perf_counter()
        call_id = uuid4().hex
        # JR-A03: the embedding model is operator-configured
        # (ai.embedding.model); the service layer never calls this without a
        # model, so an empty value here is a programming error.
        model = kwargs.get("model") or get_settings().ai.embedding.model
        if not model:
            raise ValueError("ai.embedding.model is not configured")
        response = None
        success = False
        failed = False
        try:
            response = await self.client.embeddings.create(
                model=model,
                input=text,
            )
            vec = response.data[0].embedding
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="embedding", status="success",
            )
            success = True
            return vec
        except Exception as exc:
            metrics_collector.ai_requests_total.inc(
                provider="openai", operation="embedding", status="error",
            )
            logger.error("OpenAI embedding failed (%s)", type(exc).__name__)
            raise
        finally:
            await self._observe_usage(
                response,
                model=model,
                call_id=call_id,
                status="success" if success else ("error" if failed else "incomplete"),
                started_at=t0,
            )
            duration = time.perf_counter() - t0
            metrics_collector.ai_request_duration_seconds.observe(
                duration, provider="openai", operation="embedding",
            )
