"""Tests for the OpenAI-compatible AI provider."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.providers.openai_provider import OpenAIProvider


@pytest.fixture
def provider():
    with patch("app.ai.providers.openai_provider.get_settings") as mock:
        mock_config = MagicMock()
        mock_config.ai.providers.openai.api_key = "test-key"
        mock_config.ai.providers.openai.api_base = "https://api.openai.com"
        mock_config.ai.providers.openai.model = "gpt-test"
        mock.return_value = mock_config
        with patch("app.ai.providers.openai_provider.AsyncOpenAI") as mock_client_cls:
            mock_client_cls.return_value = MagicMock()
            yield OpenAIProvider()


def _make_response(content="Hello from OpenAI!", usage=None):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    resp.usage = usage
    return resp


class TestOpenAIProvider:
    @pytest.mark.asyncio
    async def test_chat_completion_success(self, provider):
        resp = _make_response("Hello!", usage=MagicMock(prompt_tokens=5, completion_tokens=3))
        provider.client.chat.completions.create = AsyncMock(return_value=resp)

        result = await provider.chat_completion([{"role": "user", "content": "hi"}])
        assert result == "Hello!"

    @pytest.mark.asyncio
    async def test_chat_completion_empty_content(self, provider):
        resp = _make_response("")
        provider.client.chat.completions.create = AsyncMock(return_value=resp)

        result = await provider.chat_completion([{"role": "user", "content": "hi"}])
        assert result == ""

    @pytest.mark.asyncio
    async def test_chat_completion_passes_model_and_temperature(self, provider):
        resp = _make_response("ok")
        create = AsyncMock(return_value=resp)
        provider.client.chat.completions.create = create

        await provider.chat_completion(
            [{"role": "user", "content": "hi"}],
            model="custom-model", temperature=0.2, max_tokens=100,
        )
        kwargs = create.call_args.kwargs
        assert kwargs["model"] == "custom-model"
        assert kwargs["temperature"] == 0.2
        assert kwargs["max_tokens"] == 100

    @pytest.mark.asyncio
    async def test_chat_completion_propagates_error(self, provider):
        provider.client.chat.completions.create = AsyncMock(side_effect=RuntimeError("boom"))
        with pytest.raises(RuntimeError):
            await provider.chat_completion([{"role": "user", "content": "hi"}])

    @pytest.mark.asyncio
    async def test_stream_completion_yields_delta_content(self, provider):
        chunk = MagicMock()
        chunk.choices = [MagicMock()]
        chunk.choices[0].delta.content = "Hello"
        empty_chunk = MagicMock()
        empty_chunk.choices = [MagicMock()]
        empty_chunk.choices[0].delta.content = None

        async def _stream():
            yield chunk
            yield empty_chunk

        provider.client.chat.completions.create = AsyncMock(return_value=_stream())

        chunks = []
        async for c in provider.stream_completion([{"role": "user", "content": "hi"}]):
            chunks.append(c)
        assert chunks == ["Hello"]

    def test_embedding(self, provider):
        resp = MagicMock()
        resp.data = [MagicMock(embedding=[0.1, 0.2, 0.3])]
        provider.client.embeddings.create = AsyncMock(return_value=resp)

        import asyncio
        vec = asyncio.run(provider.embedding("text"))
        assert vec == [0.1, 0.2, 0.3]
