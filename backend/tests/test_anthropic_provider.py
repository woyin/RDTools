"""Tests for the Anthropic AI provider."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.providers import anthropic_provider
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


def _stream_lines():
    async def _gen():
        yield 'data: {"type":"content_block_delta","delta":{"text":"Hello"}}'
        yield 'data: not-json'
        yield 'data: {"type":"other","delta":{"text":"x"}}'
        yield 'data: {"type":"content_block_delta","delta":{"text":" world"}}'
        yield "data: [DONE]"
    return _gen()
