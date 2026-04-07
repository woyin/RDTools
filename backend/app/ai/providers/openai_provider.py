"""OpenAI-compatible AI provider."""

from collections.abc import AsyncGenerator

from openai import AsyncOpenAI

from app.ai.providers.base import AIProvider
from app.core.config import get_settings


class OpenAIProvider(AIProvider):
    def __init__(self) -> None:
        settings = get_settings()
        provider_cfg = settings.ai.providers.openai
        self.client = AsyncOpenAI(
            api_key=provider_cfg.api_key,
            base_url=provider_cfg.api_base,
        )
        self.model = provider_cfg.model

    async def chat_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> str:
        response = await self.client.chat.completions.create(
            model=kwargs.get("model", self.model),
            messages=messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 4096),
        )
        return response.choices[0].message.content or ""

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        stream = await self.client.chat.completions.create(
            model=kwargs.get("model", self.model),
            messages=messages,
            temperature=kwargs.get("temperature", 0.7),
            max_tokens=kwargs.get("max_tokens", 4096),
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
