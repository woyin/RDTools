"""Abstract base class for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator


class AIProvider(ABC):
    @abstractmethod
    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        """Send messages and return the assistant's response text."""
        ...

    @abstractmethod
    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        """Stream the assistant's response text chunk by chunk."""
        if False:
            yield ""

    async def embedding(self, text: str, **kwargs) -> list[float]:
        """Generate embedding vector for the given text.

        Returns a list of floats representing the embedding vector.
        Raises NotImplementedError if the provider does not support embeddings.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support embeddings")
