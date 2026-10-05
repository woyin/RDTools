"""Abstract base class for AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from inspect import isawaitable
from logging import Logger
from typing import Literal
from uuid import UUID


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


def with_usage_status(
    details: tuple[tuple[str, int | str], ...], *, reported: bool,
) -> tuple[tuple[str, int | str], ...]:
    """Keep a durable distinction between provider usage and absent usage."""
    fields = dict(details)
    fields["usage_status"] = "reported" if reported else "unavailable"
    return tuple(sorted(fields.items()))


@dataclass(frozen=True, slots=True)
class AIUsageContext:
    """Trusted application-owned attribution for one or more provider calls."""

    project_id: UUID | None = None
    user_id: UUID | None = None
    task_type: str = "unallocated"
    subject_id: str | None = None
    run_id: UUID | None = None
    job_id: UUID | None = None
    attempt_id: UUID | None = None
    work_item_id: UUID | None = None
    draft_id: UUID | None = None
    prompt_version: str | None = None
    feature_id: str | None = None
    budget_reservation_id: UUID | None = None
    model_name: str | None = None


_current_usage_context: ContextVar[AIUsageContext | None] = ContextVar(
    "ai_usage_context", default=None,
)


def current_usage_context() -> AIUsageContext | None:
    return _current_usage_context.get()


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


class AIEmptyResponseError(Exception):
    """Upstream AI answered with no usable content (JR-A02).

    Translated to HTTP 502 ``ai_empty_response`` by the app exception handler
    so callers never persist empty AI drafts.
    """


class AIUpstreamUnavailableError(Exception):
    """Upstream AI kept failing with a transient 5xx after one automatic retry.

    Translated to HTTP 503 ``ai_upstream_unavailable`` by the app exception
    handler so draft requests fail explicitly while the caller's input stays
    untouched (R4-T02).
    """


class AIInvalidResponseError(Exception):
    """Upstream AI answered, but the payload failed required parsing/validation.

    R6-F01: user-visible AI generation must fail explicitly instead of shipping
    a template, example or raw-text wrapper in place of the model result. The
    ``code`` attribute names the concrete rejection reason and the app
    exception handler translates it to HTTP 502 with the caller's input intact.
    """

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def as_explicit_ai_error(exc: Exception, *, http_exception_cls: type | None = None) -> Exception:
    """Map any provider failure to an explicit, user-visible AI error.

    R6-F01: when the model errors, times out, is refused or becomes unreachable,
    the caller must receive a documented error code — never a 500 and never a
    template draft. Already-explicit AI errors pass through unchanged, as do
    HTTP errors when the caller passes its class (e.g. ``ai_truncated_response``);
    every other provider/transport failure becomes
    ``AIUpstreamUnavailableError`` (HTTP 503) naming the underlying exception.
    """
    if isinstance(exc, (AIEmptyResponseError, AIUpstreamUnavailableError, AIInvalidResponseError)):
        return exc
    if http_exception_cls is not None and isinstance(exc, http_exception_cls):
        return exc
    return AIUpstreamUnavailableError(
        f"upstream AI call failed without a usable answer ({type(exc).__name__})"
    )


def _is_transient_upstream_error(exc: Exception) -> bool:
    """True for upstream errors that plausibly succeed on a second attempt."""
    for candidate in (exc, getattr(exc, 'response', None)):
        status = getattr(candidate, 'status_code', None)
        if isinstance(status, int) and 500 <= status < 600:
            return True
    return False


async def call_with_transient_retry(call, *, max_retries: int = 1):
    """Await the call, retrying at most ``max_retries`` times on transient 5xx.

    R4-T02: a temporary upstream 5xx is retried exactly once; a second failure
    raises AIUpstreamUnavailableError so callers report it explicitly instead of
    surfacing a raw provider exception. Non-transient errors are never retried.
    """
    try:
        return await call()
    except Exception as exc:
        if max_retries < 1 or not _is_transient_upstream_error(exc):
            raise
        try:
            return await call()
        except Exception as retry_exc:
            raise AIUpstreamUnavailableError('upstream AI kept failing with a transient error after one retry') from retry_exc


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


class ContextualAIProvider(AIProvider):
    """Bind trusted call attribution while preserving the text-only provider API."""

    def __init__(self, provider: AIProvider, context: AIUsageContext):
        while isinstance(provider, ContextualAIProvider):
            provider = provider._provider
        self._provider = provider
        self.context = context
        from app.ai.usage import install_usage_observer

        install_usage_observer(provider)

    def __getattr__(self, name: str):
        return getattr(self._provider, name)

    async def chat_completion(self, messages: list[dict[str, str]], **kwargs) -> str:
        from app.ai.budget import reserve_ai_budget, release_ai_budget

        reservation_id = await reserve_ai_budget(self.context, messages, kwargs)
        context = self.context
        if reservation_id is not None:
            from dataclasses import replace

            context = replace(context, budget_reservation_id=reservation_id)
        token = _current_usage_context.set(context)
        succeeded = False
        try:
            result = await self._provider.chat_completion(messages, **kwargs)
            if not isinstance(result, str) or not result.strip():
                raise AIEmptyResponseError("Upstream AI returned empty content")
            succeeded = True
            return result
        finally:
            _current_usage_context.reset(token)
            if reservation_id is not None:
                if succeeded:
                    from app.ai.budget import settle_unreported_ai_budget

                    await settle_unreported_ai_budget(reservation_id)
                else:
                    await release_ai_budget(reservation_id)

    async def stream_completion(
        self, messages: list[dict[str, str]], **kwargs
    ) -> AsyncGenerator[str, None]:
        from app.ai.budget import reserve_ai_budget, release_ai_budget

        reservation_id = await reserve_ai_budget(self.context, messages, kwargs)
        context = self.context
        if reservation_id is not None:
            from dataclasses import replace

            context = replace(context, budget_reservation_id=reservation_id)
        token = _current_usage_context.set(context)
        succeeded = False
        try:
            async for chunk in self._provider.stream_completion(messages, **kwargs):
                yield chunk
            succeeded = True
        finally:
            _current_usage_context.reset(token)
            if reservation_id is not None:
                if succeeded:
                    from app.ai.budget import settle_unreported_ai_budget

                    await settle_unreported_ai_budget(reservation_id)
                else:
                    await release_ai_budget(reservation_id)

    async def embedding(self, text: str, **kwargs) -> list[float]:
        token = _current_usage_context.set(self.context)
        try:
            return await self._provider.embedding(text, **kwargs)
        finally:
            _current_usage_context.reset(token)


def bind_usage_context(
    provider: AIProvider,
    context: AIUsageContext,
) -> AIProvider:
    while isinstance(provider, ContextualAIProvider):
        if provider.context == context:
            return provider
        provider = provider._provider
    if not hasattr(provider, "usage_observer"):
        return provider
    return ContextualAIProvider(provider, context)
