"""Tests for the Anthropic AI provider."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.providers.anthropic_provider import AnthropicProvider


@pytest.fixture
def provider():
    with patch("app.ai.providers.anthropic_provider.get_settings") as mock:
        mock_config = MagicMock()
        mock_config.ai.providers.anthropic.api_key = "test-key"
        mock_config.ai.providers.anthropic.api_base = "https://api.anthropic.com"
        mock_config.ai.providers.anthropic.model = "claude-sonnet"
        mock.return_value = mock_config
        return AnthropicProvider()

class TestAnthropicProvider:
    @pytest.mark.asyncio
    async def test_chat_completion_success(self, provider):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "content": [{"type": "text", "text": "Hello from Claude!"}],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        }
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            result = await provider.chat_completion([
                {"role": "user", "content": "hi"},
            ])

        assert result == "Hello from Claude!"

    @pytest.mark.asyncio
    async def test_chat_completion_reports_cache_aware_usage(self, provider):
        observations = []
        provider.usage_observer = observations.append
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "id": "msg-usage",
            "model": "claude-served",
            "content": [{"type": "text", "text": "Hello from Claude!"}],
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 5,
                "cache_read_input_tokens": 3,
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 2,
                    "ephemeral_1h_input_tokens": 3,
                },
                "output_tokens": 4,
            },
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            result = await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert result == "Hello from Claude!"
        assert len(observations) == 1
        observation = observations[0]
        assert observation.call_id
        assert observation.model == "claude-served"
        assert observation.request_id == "msg-usage"
        assert observation.prompt_tokens == 18
        assert observation.cached_tokens == 3
        assert observation.completion_tokens == 4
        assert observation.total_tokens == 22
        assert observation.provider_details == (
            ("cache_creation_ephemeral_1h_input_tokens", 3),
            ("cache_creation_ephemeral_5m_input_tokens", 2),
            ("cache_creation_input_tokens", 5),
            ("cache_read_input_tokens", 3),
            ("input_tokens", 10),
        )
        assert observation.status == "success"

    @pytest.mark.asyncio
    async def test_chat_completion_keeps_absent_usage_unknown(self, provider):
        observations = []
        provider.usage_observer = observations.append
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "id": "msg-no-usage",
            "content": [{"type": "text", "text": "ok"}],
        }
        mock_resp.raise_for_status = MagicMock()
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            assert await provider.chat_completion([{"role": "user", "content": "hi"}]) == "ok"

        assert len(observations) == 1
        assert observations[0].prompt_tokens is None
        assert observations[0].completion_tokens is None
        assert observations[0].total_tokens is None

    @pytest.mark.asyncio
    async def test_failed_chat_request_reports_unknown_usage_once(self, provider):
        observations = []
        provider.usage_observer = observations.append
        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = RuntimeError("upstream unavailable")
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            with pytest.raises(RuntimeError, match="upstream unavailable"):
                await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert len(observations) == 1
        assert observations[0].status == "error"
        assert observations[0].prompt_tokens is None
        assert observations[0].completion_tokens is None

    @pytest.mark.asyncio
    async def test_chat_completion_system_message(self, provider):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"content": [{"type": "text", "text": "ok"}]}
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            result = await provider.chat_completion([
                {"role": "system", "content": "be nice"},
                {"role": "user", "content": "hi"},
            ])

        assert result == "ok"
        # The posted body should include the system field.
        posted_body = mock_client.post.call_args.kwargs["json"]
        assert posted_body["system"] == "be nice"

    @pytest.mark.asyncio
    async def test_chat_completion_empty_content(self, provider):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"content": []}
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            result = await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert result == ""

    @pytest.mark.asyncio
    async def test_headers(self, provider):
        headers = provider._headers()
        assert headers["x-api-key"] == "test-key"
        assert headers["anthropic-version"] == "2023-06-01"


    @pytest.mark.asyncio
    async def test_stream_completion_yields_text(self, provider):
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        # aiter_lines() must return an async generator (not a coroutine), so we
        # point it at the plain generator function directly.
        mock_resp.aiter_lines = _stream_lines

        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)

        # stream() returns an async context manager, not a coroutine.
        stream_cm = MagicMock()
        stream_cm.__aenter__ = AsyncMock(return_value=mock_resp)
        stream_cm.__aexit__ = AsyncMock(return_value=None)
        mock_client.stream = MagicMock(return_value=stream_cm)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            chunks = []
            async for chunk in provider.stream_completion([{"role": "user", "content": "hi"}]):
                chunks.append(chunk)

        assert chunks == ["Hello", " world"]

    @pytest.mark.asyncio
    async def test_stream_completion_aggregates_usage_snapshots_once(self, provider):
        observations = []
        provider.usage_observer = observations.append
        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.aiter_lines = lambda: _stream_lines_with_usage()
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        stream_cm = MagicMock()
        stream_cm.__aenter__ = AsyncMock(return_value=mock_resp)
        stream_cm.__aexit__ = AsyncMock(return_value=None)
        mock_client.stream = MagicMock(return_value=stream_cm)

        with patch("httpx.AsyncClient") as mock_cls:
            mock_cls.return_value = mock_client
            chunks = [
                chunk async for chunk in provider.stream_completion(
                    [{"role": "user", "content": "hi"}]
                )
            ]

        assert chunks == ["Hello"]
        assert len(observations) == 1
        observation = observations[0]
        assert observation.request_id == "msg-stream"
        assert observation.prompt_tokens == 12
        assert observation.completion_tokens == 11
        assert observation.total_tokens == 23
        assert observation.cached_tokens == 3
        assert observation.status == "success"
        assert ("usage_status", "reported") in observation.provider_details


def _stream_lines():
    async def _gen():
        yield 'data: {"type":"content_block_delta","delta":{"text":"Hello"}}'
        yield 'data: not-json'
        yield 'data: {"type":"other","delta":{"text":"x"}}'
        yield 'data: {"type":"content_block_delta","delta":{"text":" world"}}'
        yield "data: [DONE]"
    return _gen()


def _stream_lines_with_usage():
    async def _gen():
        yield (
            'data: {"type":"message_start","message":{"id":"msg-stream",'
            '"usage":{"input_tokens":9,"cache_creation_input_tokens":0,'
            '"cache_read_input_tokens":3,"output_tokens":1}}}'
        )
        yield 'data: {"type":"content_block_delta","delta":{"text":"Hello"}}'
        yield 'data: {"type":"message_delta","usage":{"output_tokens":11}}'
        yield 'data: {"type":"message_stop"}'

    return _gen()
