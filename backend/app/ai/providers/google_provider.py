"""Google AI provider (placeholder)."""

from collections.abc import AsyncGenerator

from app.ai.providers.base import AIProvider


class GoogleAIProvider(AIProvider):
    async def chat_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> str:
        raise NotImplementedError(
            "Google AI provider not yet implemented. Configure openai provider instead."
        )

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        raise NotImplementedError(
            "Google AI provider not yet implemented. Configure openai provider instead."
        )
        yield ""  # pragma: no cover — make this a generator
