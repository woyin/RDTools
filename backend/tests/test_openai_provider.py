"""Tests for the OpenAI-compatible AI provider."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.providers.base import AIEmptyResponseError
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
        # JR-A02: an empty upstream answer is an explicit 502 ai_empty_response,
        # never a silent empty draft.
        resp = _make_response("")
        provider.client.chat.completions.create = AsyncMock(return_value=resp)

        with pytest.raises(AIEmptyResponseError):
            await provider.chat_completion([{"role": "user", "content": "hi"}])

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

    @pytest.mark.asyncio
    async def test_chat_completion_reports_provider_usage_without_changing_text(self, provider):
        observations = []
        provider.usage_observer = observations.append
        usage = SimpleNamespace(
            prompt_tokens=11,
            completion_tokens=7,
            total_tokens=18,
            prompt_tokens_details=SimpleNamespace(cached_tokens=4),
        )
        response = SimpleNamespace(
            model_extra={},
            choices=[SimpleNamespace(message=SimpleNamespace(content="actual answer"))],
            usage=usage,
            id="chatcmpl-usage",
        )
        provider.client.chat.completions.create = AsyncMock(return_value=response)

        result = await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert result == "actual answer"
        assert len(observations) == 1
        assert observations[0].provider == "openai"
        assert observations[0].model == "gpt-test"
        assert observations[0].request_id == "chatcmpl-usage"
        assert observations[0].prompt_tokens == 11
        assert observations[0].completion_tokens == 7
        assert observations[0].total_tokens == 18
        assert observations[0].cached_tokens == 4
        assert observations[0].status == "success"

    @pytest.mark.asyncio
    async def test_chat_completion_reports_missing_usage_as_unknown(self, provider):
        observations = []
        provider.usage_observer = observations.append
        response = SimpleNamespace(
            model_extra={},
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
            usage=None,
            id="chatcmpl-no-usage",
        )
        provider.client.chat.completions.create = AsyncMock(return_value=response)

        assert await provider.chat_completion([{"role": "user", "content": "hi"}]) == "ok"

        assert len(observations) == 1
        assert observations[0].prompt_tokens is None
        assert observations[0].completion_tokens is None
        assert observations[0].total_tokens is None
        assert observations[0].cached_tokens is None

    @pytest.mark.asyncio
    async def test_retry_attempts_receive_distinct_call_ids(self, provider):
        observations = []
        provider.usage_observer = observations.append
        response = SimpleNamespace(
            model_extra={},
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
            usage=None,
            id="chatcmpl-replayed",
        )
        provider.client.chat.completions.create = AsyncMock(return_value=response)

        for _ in range(2):
            await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert len(observations) == 2
        assert observations[0].call_id
        assert observations[1].call_id
        assert observations[0].call_id != observations[1].call_id

    @pytest.mark.asyncio
    async def test_async_usage_observer_failure_does_not_change_completion(self, provider):
        async def broken_observer(_observation):
            raise RuntimeError("accounting store unavailable")

        provider.usage_observer = broken_observer
        response = SimpleNamespace(
            model_extra={},
            choices=[SimpleNamespace(message=SimpleNamespace(content="still returned"))],
            usage=None,
            id="chatcmpl-observer-error",
        )
        provider.client.chat.completions.create = AsyncMock(return_value=response)

        assert await provider.chat_completion([{"role": "user", "content": "hi"}]) == (
            "still returned"
        )

    @pytest.mark.asyncio
    async def test_failed_chat_completion_reports_usage_returned_by_provider(self, provider):
        observations = []
        provider.usage_observer = observations.append
        response = SimpleNamespace(
            model_extra={},
            choices=[],
            usage=SimpleNamespace(
                prompt_tokens=6,
                completion_tokens=0,
                total_tokens=6,
                prompt_tokens_details=SimpleNamespace(cached_tokens=0),
            ),
            id="chatcmpl-invalid",
        )
        provider.client.chat.completions.create = AsyncMock(return_value=response)

        with pytest.raises(AIEmptyResponseError, match="no choices"):
            await provider.chat_completion([{"role": "user", "content": "hi"}])

        assert len(observations) == 1
        assert observations[0].status == "error"
        assert observations[0].prompt_tokens == 6
        assert observations[0].completion_tokens == 0

    @pytest.mark.asyncio
    async def test_stream_completion_reports_usage_once_at_end(self, provider):
        observations = []
        provider.usage_observer = observations.append
        usage = SimpleNamespace(
            prompt_tokens=13,
            completion_tokens=5,
            total_tokens=18,
            prompt_tokens_details=SimpleNamespace(cached_tokens=3),
        )
        content_chunk = SimpleNamespace(
            id="chatcmpl-stream", choices=[SimpleNamespace(delta=SimpleNamespace(content="Hi"))],
            usage=None,
        )
        usage_chunk = SimpleNamespace(id="chatcmpl-stream", choices=[], usage=usage)

        async def stream():
            yield content_chunk
            yield usage_chunk

        create = AsyncMock(return_value=stream())
        provider.client.chat.completions.create = create

        chunks = [c async for c in provider.stream_completion([{"role": "user", "content": "hi"}])]

        assert chunks == ["Hi"]
        assert create.call_args.kwargs["stream_options"] == {"include_usage": True}
        assert len(observations) == 1
        assert observations[0].prompt_tokens == 13
        assert observations[0].completion_tokens == 5
        assert observations[0].cached_tokens == 3
        assert observations[0].status == "success"
        assert observations[0].provider_details == (("usage_status", "reported"),)

    @pytest.mark.asyncio
    async def test_cancelled_stream_reports_partial_usage_once(self, provider):
        observations = []
        provider.usage_observer = observations.append
        content_chunk = SimpleNamespace(
            id="chatcmpl-cancel", choices=[SimpleNamespace(delta=SimpleNamespace(content="Hi"))],
            usage=None,
        )

        async def stream():
            yield content_chunk
            await asyncio.Event().wait()

        provider.client.chat.completions.create = AsyncMock(return_value=stream())
        first_chunk_seen = asyncio.Event()

        async def consume():
            async for value in provider.stream_completion(
                [{"role": "user", "content": "hi"}]
            ):
                assert value == "Hi"
                first_chunk_seen.set()

        task = asyncio.create_task(consume())
        await asyncio.wait_for(first_chunk_seen.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert len(observations) == 1
        assert observations[0].status == "incomplete"
        assert observations[0].prompt_tokens is None
        assert observations[0].completion_tokens is None
        assert observations[0].provider_details == (("usage_status", "unavailable"),)

    @pytest.mark.asyncio
    async def test_stream_failure_reports_known_usage_once(self, provider):
        observations = []
        provider.usage_observer = observations.append
        usage = SimpleNamespace(
            prompt_tokens=9,
            completion_tokens=2,
            total_tokens=11,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        )

        async def stream():
            yield SimpleNamespace(id="chatcmpl-failed", choices=[], usage=usage)
            raise RuntimeError("stream interrupted")

        provider.client.chat.completions.create = AsyncMock(return_value=stream())

        with pytest.raises(RuntimeError, match="stream interrupted"):
            async for _ in provider.stream_completion([{"role": "user", "content": "hi"}]):
                pass

        assert len(observations) == 1
        assert observations[0].status == "error"
        assert observations[0].prompt_tokens == 9
        assert observations[0].completion_tokens == 2


@pytest.mark.asyncio
async def test_structured_length_finish_is_not_partial_success(provider):
    from fastapi import HTTPException
    observations = []
    provider.usage_observer = observations.append
    response = SimpleNamespace(model_extra={}, choices=[SimpleNamespace(message=SimpleNamespace(content='{"requirements": []}'), finish_reason='length')], usage=SimpleNamespace(prompt_tokens=9, completion_tokens=10, total_tokens=19), id='truncated')
    provider.client.chat.completions.create = AsyncMock(return_value=response)
    with pytest.raises(HTTPException) as failure:
        await provider.chat_completion([{'role': 'user', 'content': '需求'}], response_format={'type': 'json_object'})
    assert failure.value.detail['code'] == 'ai_truncated_response'
    assert observations[0].total_tokens == 19
    assert observations[0].status == 'incomplete'
    assert provider.client.chat.completions.create.await_count == 1
