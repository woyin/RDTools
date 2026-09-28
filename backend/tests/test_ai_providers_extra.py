"""Extra AI provider tests.

Covers the remaining branches of the provider layer and the provider
factory in app.ai.services.base:
- AIProvider base class (abstract stream body, embedding default)
- LocalProvider chat/stream success and error paths
- Anthropic/Google stream error paths, system-prompt branches, and
  SSE noise handling
- OpenAI stream/embedding error paths
- services.base.get_provider() resolution for every provider name

All HTTP/SDK calls are replaced by mocks; nothing touches the network.
"""

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.ai.providers import anthropic_provider as anthropic_mod
from app.ai.providers import google_provider as google_mod
from app.ai.providers import local_provider as local_mod
from app.ai.providers import openai_provider as openai_mod
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.base import AIProvider
from app.ai.providers.google_provider import GoogleAIProvider
from app.ai.providers.local_provider import LocalProvider
from app.ai.providers.openai_provider import OpenAIProvider
from app.ai.services import base as services_base
from app.ai.services.base import BaseAIService


class DummyProvider(AIProvider):
    """Concrete provider used to exercise the abstract base class."""

    async def chat_completion(self, messages, **kwargs):
        return "ok"

    async def stream_completion(self, messages, **kwargs):
        yield "x"


# ---------------------------------------------------------------------------
# providers/base.py
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_base_stream_completion_body_yields_nothing():
    # Invoke the abstract base implementation directly: its body is a
    # guarded no-op (`if False: yield`).
    gen = AIProvider.stream_completion(DummyProvider(), [])
    assert [chunk async for chunk in gen] == []


@pytest.mark.asyncio
async def test_base_embedding_raises_not_implemented():
    with pytest.raises(NotImplementedError, match="does not support embeddings"):
        await DummyProvider().embedding("text")


# ---------------------------------------------------------------------------
# local_provider.py
# ---------------------------------------------------------------------------


@pytest.fixture
def local_provider(monkeypatch):
    cfg = MagicMock()
    cfg.ai.providers.local.api_key = ""
    cfg.ai.providers.local.api_base = "http://localhost:11434/v1"
    cfg.ai.providers.local.model = "llama3"
    monkeypatch.setattr(local_mod, "get_settings", lambda: cfg)
    monkeypatch.setattr(local_mod, "AsyncOpenAI", lambda **kw: MagicMock())
    return LocalProvider()


def _chat_response(content="local-hello"):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


@pytest.mark.asyncio
async def test_local_chat_completion_success(local_provider):
    create = AsyncMock(return_value=_chat_response())
    local_provider.client.chat.completions.create = create

    result = await local_provider.chat_completion(
        [{"role": "user", "content": "hi"}]
    )
    assert result == "local-hello"
    kwargs = create.call_args.kwargs
    assert kwargs["model"] == "llama3"
    assert kwargs["temperature"] == 0.7
    assert kwargs["max_tokens"] == 4096


@pytest.mark.asyncio
async def test_local_chat_completion_custom_kwargs(local_provider):
    create = AsyncMock(return_value=_chat_response(""))
    local_provider.client.chat.completions.create = create

    result = await local_provider.chat_completion(
        [{"role": "user", "content": "hi"}],
        model="qwen2",
        temperature=0.1,
        max_tokens=16,
    )
    assert result == ""
    kwargs = create.call_args.kwargs
    assert kwargs["model"] == "qwen2"
    assert kwargs["temperature"] == 0.1
    assert kwargs["max_tokens"] == 16


@pytest.mark.asyncio
async def test_local_chat_completion_reports_only_provider_usage(local_provider):
    observations = []
    local_provider.usage_observer = observations.append
    response = _chat_response("kept text")
    response.id = "local-request-1"
    response.model = "llama3-server"
    response.usage = MagicMock(
        prompt_tokens=23,
        completion_tokens=7,
        total_tokens=30,
        prompt_tokens_details=MagicMock(cached_tokens=3),
    )
    local_provider.client.chat.completions.create = AsyncMock(return_value=response)

    result = await local_provider.chat_completion([{"role": "user", "content": "hi"}])

    assert result == "kept text"
    assert len(observations) == 1
    observation = observations[0]
    assert observation.provider == "local"
    assert observation.model == "llama3-server"
    assert observation.prompt_tokens == 23
    assert observation.completion_tokens == 7
    assert observation.total_tokens == 30
    assert observation.cached_tokens == 3
    assert observation.request_id == "local-request-1"
    assert observation.status == "success"


@pytest.mark.asyncio
async def test_local_chat_without_reported_usage_keeps_counts_unknown(local_provider):
    observations = []
    local_provider.usage_observer = observations.append
    local_provider.client.chat.completions.create = AsyncMock(return_value=_chat_response())

    assert await local_provider.chat_completion([{"role": "user", "content": "hi"}]) == "local-hello"

    assert len(observations) == 1
    assert observations[0].prompt_tokens is None
    assert observations[0].completion_tokens is None
    assert observations[0].total_tokens is None
    assert observations[0].cached_tokens is None


@pytest.mark.asyncio
async def test_local_stream_reports_usage_without_changing_text(local_provider):
    observations = []
    local_provider.usage_observer = observations.append
    text_chunk = MagicMock()
    text_chunk.id = "local-stream-1"
    text_chunk.usage = None
    text_chunk.choices = [MagicMock()]
    text_chunk.choices[0].delta.content = "hello"
    usage_chunk = MagicMock()
    usage_chunk.id = "local-stream-1"
    usage_chunk.choices = []
    usage_chunk.usage = MagicMock(
        prompt_tokens=11,
        completion_tokens=4,
        total_tokens=15,
        prompt_tokens_details=None,
    )

    async def _stream():
        yield text_chunk
        yield usage_chunk

    create = AsyncMock(return_value=_stream())
    local_provider.client.chat.completions.create = create

    result = [piece async for piece in local_provider.stream_completion(
        [{"role": "user", "content": "hi"}]
    )]

    assert result == ["hello"]
    assert create.call_args.kwargs["stream_options"] == {"include_usage": True}
    assert len(observations) == 1
    assert observations[0].prompt_tokens == 11
    assert observations[0].completion_tokens == 4
    assert observations[0].status == "success"
    assert observations[0].provider_details == (("usage_status", "reported"),)


@pytest.mark.asyncio
async def test_local_chat_completion_error(local_provider):
    local_provider.client.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("connection refused")
    )
    with pytest.raises(RuntimeError, match="connection refused"):
        await local_provider.chat_completion([{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_local_stream_completion_yields_and_skips(local_provider):
    chunk_text = MagicMock()
    chunk_text.choices = [MagicMock()]
    chunk_text.choices[0].delta.content = "He"

    chunk_no_choices = MagicMock()
    chunk_no_choices.choices = []

    chunk_empty = MagicMock()
    chunk_empty.choices = [MagicMock()]
    chunk_empty.choices[0].delta.content = None

    async def _stream():
        yield chunk_text
        yield chunk_no_choices
        yield chunk_empty

    create = AsyncMock(return_value=_stream())
    local_provider.client.chat.completions.create = create

    chunks = []
    async for piece in local_provider.stream_completion(
        [{"role": "user", "content": "hi"}]
    ):
        chunks.append(piece)

    assert chunks == ["He"]
    assert create.call_args.kwargs["stream"] is True


@pytest.mark.asyncio
async def test_local_stream_completion_error(local_provider):
    local_provider.client.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("boom")
    )
    with pytest.raises(RuntimeError, match="boom"):
        async for _ in local_provider.stream_completion(
            [{"role": "user", "content": "hi"}]
        ):
            pass


# ---------------------------------------------------------------------------
# anthropic_provider.py error and stream branches
# ---------------------------------------------------------------------------


@pytest.fixture
def anthropic(monkeypatch):
    cfg = MagicMock()
    cfg.ai.providers.anthropic.api_key = "test-key"
    cfg.ai.providers.anthropic.api_base = ""
    cfg.ai.providers.anthropic.model = "claude-test"
    monkeypatch.setattr(anthropic_mod, "get_settings", lambda: cfg)
    return AnthropicProvider()


def _patch_httpx(monkeypatch, client):
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **kw: client)


def _httpx_client(post=None, stream=None):
    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    if post is not None:
        client.post = AsyncMock(return_value=post)
    if stream is not None:
        stream_cm = MagicMock()
        stream_cm.__aenter__ = AsyncMock(return_value=stream)
        stream_cm.__aexit__ = AsyncMock(return_value=None)
        client.stream = MagicMock(return_value=stream_cm)
    return client


def _sse_line_gen(lines):
    async def _gen():
        for line in lines:
            yield line

    return _gen()


@pytest.mark.asyncio
async def test_anthropic_chat_completion_http_error(anthropic, monkeypatch):
    resp = MagicMock()
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError(
            "server error", request=MagicMock(), response=MagicMock()
        )
    )
    _patch_httpx(monkeypatch, _httpx_client(post=resp))

    with pytest.raises(httpx.HTTPStatusError):
        await anthropic.chat_completion([{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_anthropic_stream_with_system_and_noise_lines(
    anthropic, monkeypatch
):
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.aiter_lines = lambda: _sse_line_gen(
        [
            "event: ping",  # not a data line -> skipped
            'data: {"type":"content_block_delta","delta":{"text":"嗨"}}',
        ]
    )
    client = _httpx_client(stream=resp)
    _patch_httpx(monkeypatch, client)

    chunks = []
    async for piece in anthropic.stream_completion(
        [
            {"role": "system", "content": "友善"},
            {"role": "user", "content": "hi"},
        ]
    ):
        chunks.append(piece)

    assert chunks == ["嗨"]
    body = client.stream.call_args.kwargs["json"]
    assert body["system"] == "友善"
    assert body["stream"] is True
    # The system message must not appear in the messages array.
    assert all(m["role"] != "system" for m in body["messages"])


@pytest.mark.asyncio
async def test_anthropic_stream_http_error(anthropic, monkeypatch):
    resp = MagicMock()
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError(
            "bad gateway", request=MagicMock(), response=MagicMock()
        )
    )
    _patch_httpx(monkeypatch, _httpx_client(stream=resp))

    with pytest.raises(httpx.HTTPStatusError):
        async for _ in anthropic.stream_completion(
            [{"role": "user", "content": "hi"}]
        ):
            pass


# ---------------------------------------------------------------------------
# google_provider.py stream branches
# ---------------------------------------------------------------------------


@pytest.fixture
def google(monkeypatch):
    cfg = MagicMock()
    cfg.ai.providers.google.api_key = "test-key"
    cfg.ai.providers.google.model = "gemini-test"
    monkeypatch.setattr(google_mod, "get_settings", lambda: cfg)
    return GoogleAIProvider()


@pytest.mark.asyncio
async def test_google_stream_with_system_noise_and_bad_chunks(
    google, monkeypatch
):
    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.aiter_lines = lambda: _sse_line_gen(
        [
            'data: {"candidates":[{"content":{"parts":[{"text":"A"}]}}]}',
            "data: not-json",  # JSONDecodeError -> skipped
            'data: {"candidates":[]}',  # no candidates -> skipped
        ]
    )
    client = _httpx_client(stream=resp)
    _patch_httpx(monkeypatch, client)

    chunks = []
    async for piece in google.stream_completion(
        [
            {"role": "system", "content": "Be brief"},
            {"role": "user", "content": "hi"},
        ]
    ):
        chunks.append(piece)

    assert chunks == ["A"]
    body = client.stream.call_args.kwargs["json"]
    assert body["systemInstruction"]["parts"][0]["text"] == "Be brief"


@pytest.mark.asyncio
async def test_google_stream_http_error(google, monkeypatch):
    resp = MagicMock()
    resp.raise_for_status = MagicMock(
        side_effect=httpx.HTTPStatusError(
            "quota", request=MagicMock(), response=MagicMock()
        )
    )
    _patch_httpx(monkeypatch, _httpx_client(stream=resp))

    with pytest.raises(httpx.HTTPStatusError):
        async for _ in google.stream_completion(
            [{"role": "user", "content": "hi"}]
        ):
            pass


# ---------------------------------------------------------------------------
# openai_provider.py error branches
# ---------------------------------------------------------------------------


@pytest.fixture
def openai_provider(monkeypatch):
    cfg = MagicMock()
    cfg.ai.providers.openai.api_key = "test-key"
    cfg.ai.providers.openai.api_base = "https://api.openai.com/v1"
    cfg.ai.providers.openai.model = "gpt-test"
    monkeypatch.setattr(openai_mod, "get_settings", lambda: cfg)
    monkeypatch.setattr(openai_mod, "AsyncOpenAI", lambda **kw: MagicMock())
    return OpenAIProvider()


@pytest.mark.asyncio
async def test_openai_stream_completion_error(openai_provider):
    openai_provider.client.chat.completions.create = AsyncMock(
        side_effect=RuntimeError("stream broke")
    )
    with pytest.raises(RuntimeError, match="stream broke"):
        async for _ in openai_provider.stream_completion(
            [{"role": "user", "content": "hi"}]
        ):
            pass


@pytest.mark.asyncio
async def test_openai_embedding_error(openai_provider):
    openai_provider.client.embeddings.create = AsyncMock(
        side_effect=RuntimeError("embedding failed")
    )
    with pytest.raises(RuntimeError, match="embedding failed"):
        await openai_provider.embedding("some text")


# ---------------------------------------------------------------------------
# services/base.py: get_provider resolution and _ensure_db
# ---------------------------------------------------------------------------


def _settings_with_provider(name):
    settings = MagicMock()
    settings.ai.default_provider = name
    return settings


def test_get_provider_anthropic(monkeypatch):
    monkeypatch.setattr(
        services_base, "get_settings", lambda: _settings_with_provider("anthropic")
    )
    sentinel = object()
    monkeypatch.setattr(
        "app.ai.providers.anthropic_provider.AnthropicProvider", lambda: sentinel
    )
    assert services_base.get_provider() is sentinel


def test_get_provider_google(monkeypatch):
    monkeypatch.setattr(
        services_base, "get_settings", lambda: _settings_with_provider("google")
    )
    sentinel = object()
    monkeypatch.setattr(
        "app.ai.providers.google_provider.GoogleAIProvider", lambda: sentinel
    )
    assert services_base.get_provider() is sentinel


def test_get_provider_local(monkeypatch):
    monkeypatch.setattr(
        services_base, "get_settings", lambda: _settings_with_provider("local")
    )
    sentinel = object()
    monkeypatch.setattr(
        "app.ai.providers.local_provider.LocalProvider", lambda: sentinel
    )
    assert services_base.get_provider() is sentinel


def test_get_provider_unknown_raises(monkeypatch):
    monkeypatch.setattr(
        services_base, "get_settings", lambda: _settings_with_provider("nope")
    )
    with pytest.raises(ValueError, match="Unknown AI provider: nope"):
        services_base.get_provider()


def test_base_service_ensure_db_returns_session():
    session = object()
    svc = BaseAIService(provider=DummyProvider(), db=session, feature="f")
    assert svc._ensure_db() is session
    assert svc._has_db() is True
    assert svc.feature == "f"
