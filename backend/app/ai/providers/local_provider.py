"""Local AI provider for Ollama / vLLM via OpenAI-compatible API."""

from collections.abc import AsyncGenerator
from typing import cast

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.ai.providers.base import AIProvider
from app.core.config import get_settings


class LocalProvider(AIProvider):
    """Provider that talks to a locally-hosted model (Ollama, vLLM, etc.)."""

    def __init__(self) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.local
        self.client = AsyncOpenAI(
            api_key=provider_cfg.api_key or "not-needed",
            base_url=provider_cfg.api_base,
        )
        self.model = provider_cfg.model

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
        response = await self.client.chat.completions.create(
            model=kwargs.get("model", self.model),
            messages=typed_messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 4096),
        )
        return response.choices[0].message.content or ""

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        typed_messages = cast(list[ChatCompletionMessageParam], messages)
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
