"""Abstract base class for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from inspect import isawaitable
from logging import Logger
from typing import Literal


@dataclass(frozen=True, slots=True)
class AIUsageObservation:
    """Provider-reported usage for one model request.

    Token values remain ``None`` when the provider did not report them. This
    keeps missing measurements distinct from a real zero-token measurement.
    """

    call_id: str
    provider: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    cached_tokens: int | None
    status: Literal["success", "error", "incomplete"]
    latency_ms: int
    request_id: str | None = None
    provider_details: tuple[tuple[str, int | str], ...] = ()


AIUsageObserver = Callable[
    [AIUsageObservation], Awaitable[None] | None,
]


async def notify_usage_observer(
    observer: AIUsageObserver | None,
    observation: AIUsageObservation,
    *,
    logger: Logger,
) -> None:
    """Notify optional accounting hooks without changing provider results."""
    if observer is None:
        return
    try:
        result = observer(observation)
        if isawaitable(result):
            await result
    except Exception as exc:
        logger.warning("AI usage observer failed (%s)", type(exc).__name__)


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
        # Intentional: the unreachable ``yield`` makes this an async generator
        # so subclasses must implement it as one (and callers can rely on the
        # ``async for`` interface). Kept unreachable on purpose.
        if False:
            yield ""

    async def embedding(self, text: str, **kwargs) -> list[float]:
        """Generate embedding vector for the given text.

        Returns a list of floats representing the embedding vector.
        Raises NotImplementedError if the provider does not support embeddings.
        """
        raise NotImplementedError(f"{type(self).__name__} does not support embeddings")
