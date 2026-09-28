"""Tests for Google Gemini usage capture and response compatibility."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.ai.providers import google_provider as google_mod
from app.ai.providers.google_provider import GoogleAIProvider


@pytest.fixture
def provider(monkeypatch):
    config = MagicMock()
    config.ai.providers.google.api_key = "test-key"
    config.ai.providers.google.model = "gemini-test"
    monkeypatch.setattr(google_mod, "get_settings", lambda: config)
    return GoogleAIProvider()


def _httpx_client(*, post=None, stream=None):
    client = AsyncMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    if post is not None:
        client.post = AsyncMock(return_value=post)
    if stream is not None:
        stream_context = MagicMock()
        stream_context.__aenter__ = AsyncMock(return_value=stream)
        stream_context.__aexit__ = AsyncMock(return_value=None)
        client.stream = MagicMock(return_value=stream_context)
    return client


def _response(data):
    response = MagicMock()
    response.raise_for_status = MagicMock()
    response.json.return_value = data
    return response


def _sse_response(lines):
    response = MagicMock()
    response.raise_for_status = MagicMock()

    async def stream_lines():
        for line in lines:
            yield line

    response.aiter_lines = stream_lines
    return response


def _usage_metadata(*, prompt, cached, candidates, total, thoughts=None):
    usage = {
        "promptTokenCount": prompt,
        "cachedContentTokenCount": cached,
        "candidatesTokenCount": candidates,
        "totalTokenCount": total,
        "promptTokensDetails": [{"modality": "TEXT", "tokenCount": prompt}],
        "cacheTokensDetails": [{"modality": "TEXT", "tokenCount": cached}],
        "candidatesTokensDetails": [{"modality": "TEXT", "tokenCount": candidates}],
        "serviceTier": "default",
    }
    if thoughts is not None:
        usage["thoughtsTokenCount"] = thoughts
    return usage


@pytest.mark.asyncio
async def test_google_chat_completion_reports_usage_and_preserves_text(provider, monkeypatch):
    observations = []
    provider.usage_observer = observations.append
    data = {
        "responseId": "response-1",
        "modelVersion": "gemini-served",
        "candidates": [{"content": {"parts": [{"text": "Hello"}, {"text": " Gemini"}]}}],
        "usageMetadata": _usage_metadata(
            prompt=20, cached=4, candidates=7, total=31, thoughts=4,
        ) | {"toolUsePromptTokenCount": 0},
    }
    monkeypatch.setattr(google_mod.httpx, "AsyncClient", lambda **_: _httpx_client(post=_response(data)))

    result = await provider.chat_completion([{"role": "user", "content": "hi"}])

    assert result == "Hello Gemini"
    assert len(observations) == 1
    observation = observations[0]
    assert observation.provider == "google"
    assert observation.call_id
    assert observation.request_id == "response-1"
    assert observation.model == "gemini-served"
    assert observation.prompt_tokens == 20
    assert observation.cached_tokens == 4
    assert observation.completion_tokens == 7
    assert observation.total_tokens == 31
    assert observation.provider_details == (
        ("cacheTokensDetails[0].TEXT", 4),
        ("candidatesTokensDetails[0].TEXT", 7),
        ("promptTokensDetails[0].TEXT", 20),
        ("serviceTier", "default"),
        ("thoughtsTokenCount", 4),
        ("toolUsePromptTokenCount", 0),
    )


@pytest.mark.asyncio
async def test_google_missing_usage_stays_unknown_and_retry_ids_are_unique(provider, monkeypatch):
    observations = []
    provider.usage_observer = observations.append
    response = _response({
        "responseId": "same-upstream-id",
        "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
    })
    monkeypatch.setattr(google_mod.httpx, "AsyncClient", lambda **_: _httpx_client(post=response))

    assert await provider.chat_completion([{"role": "user", "content": "hi"}]) == "ok"
    assert await provider.chat_completion([{"role": "user", "content": "hi"}]) == "ok"

    assert len(observations) == 2
    assert observations[0].prompt_tokens is None
    assert observations[0].completion_tokens is None
    assert observations[0].total_tokens is None
    assert observations[0].call_id != observations[1].call_id


@pytest.mark.asyncio
async def test_google_stream_uses_latest_cumulative_usage_once(provider, monkeypatch):
    observations = []
    provider.usage_observer = observations.append
    lines = [
        "data: " + json.dumps({
            "responseId": "response-stream",
            "modelVersion": "gemini-v1",
            "candidates": [{"content": {"parts": [{"text": "Hello"}]}}],
            "usageMetadata": {
                "promptTokenCount": 5,
                "candidatesTokenCount": 2,
                "totalTokenCount": 7,
            },
        }),
        "data: " + json.dumps({
            "responseId": "response-stream",
            "modelVersion": "gemini-v1",
            "candidates": [{"content": {"parts": [{"text": "!"}]}}],
            "usageMetadata": _usage_metadata(
                prompt=12, cached=3, candidates=6, total=20, thoughts=2,
            ),
        }),
    ]
    stream = _sse_response(lines)
    monkeypatch.setattr(google_mod.httpx, "AsyncClient", lambda **_: _httpx_client(stream=stream))

    chunks = [
        chunk async for chunk in provider.stream_completion([{"role": "user", "content": "hi"}])
    ]

    assert chunks == ["Hello", "!"]
    assert len(observations) == 1
    observation = observations[0]
    assert observation.request_id == "response-stream"
    assert observation.model == "gemini-v1"
    assert observation.prompt_tokens == 12
    assert observation.cached_tokens == 3
    assert observation.completion_tokens == 6
    assert observation.total_tokens == 20
    assert observation.status == "success"
    assert ("usage_status", "reported") in observation.provider_details


@pytest.mark.asyncio
async def test_google_stream_failure_keeps_only_provider_reported_usage(provider, monkeypatch):
    observations = []
    provider.usage_observer = observations.append
    response = MagicMock()
    response.raise_for_status = MagicMock()

    async def stream_lines():
        yield "data: " + json.dumps({
            "responseId": "response-partial",
            "candidates": [{"content": {"parts": [{"text": "partial"}]}}],
            "usageMetadata": {
                "promptTokenCount": 8,
                "cachedContentTokenCount": 2,
                "candidatesTokenCount": 3,
                "totalTokenCount": 13,
            },
        })
        raise RuntimeError("connection dropped")

    response.aiter_lines = stream_lines
    monkeypatch.setattr(
        google_mod.httpx,
        "AsyncClient",
        lambda **_: _httpx_client(stream=response),
    )

    with pytest.raises(RuntimeError, match="connection dropped"):
        async for _ in provider.stream_completion([{"role": "user", "content": "hi"}]):
            pass

    assert len(observations) == 1
    assert observations[0].status == "error"
    assert observations[0].prompt_tokens == 8
    assert observations[0].cached_tokens == 2
    assert observations[0].completion_tokens == 3
    assert observations[0].total_tokens == 13
