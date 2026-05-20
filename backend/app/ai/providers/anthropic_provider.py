"""Anthropic AI provider using the Anthropic SDK."""

from collections.abc import AsyncGenerator

from anthropic import AsyncAnthropic

from app.ai.providers.base import AIProvider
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

        response = await self.client.messages.create(
            model=kwargs.get("model", self.model),
            max_tokens=kwargs.get("max_tokens", 4096),
            system=system_content.strip() if system_content else None,
            messages=chat_messages,
            temperature=kwargs.get("temperature", 0.7),
        )
        return response.content[0].text if response.content else ""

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

        async with self.client.messages.stream(
            model=kwargs.get("model", self.model),
            max_tokens=kwargs.get("max_tokens", 4096),
            system=system_content.strip() if system_content else None,
            messages=chat_messages,
            temperature=kwargs.get("temperature", 0.7),
        ) as stream:
            async for text in stream.text_stream:
                yield text
