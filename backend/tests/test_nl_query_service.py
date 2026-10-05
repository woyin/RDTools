"""Tests for the natural-language query service."""

import pytest

from app.ai.providers.base import AIInvalidResponseError, AIProvider
from app.ai.services.nl_query_service import NLQueryService


class FakeProvider(AIProvider):
    def __init__(self, response: str = "{}"):
        self.response = response
        self.calls = []
        self.last_kwargs = None

    async def chat_completion(self, messages, **kwargs):
        self.calls.append(messages)
        self.last_kwargs = kwargs
        return self.response

    async def stream_completion(self, messages, **kwargs):
        yield self.response


@pytest.fixture
def service():
    return NLQueryService(provider=FakeProvider())


@pytest.mark.asyncio
async def test_parse_nl_query_calls_provider(service):
    service.provider.response = '{"filters": {"status": "done"}}'
    result = await service.parse_natural_language_query("show done items")
    assert result == {"filters": {"status": "done"}}
    assert service.provider.calls
    assert service.provider.last_kwargs["temperature"] == 0.1


@pytest.mark.asyncio
async def test_parse_nl_query_uses_query_in_prompt(service):
    await service.parse_natural_language_query("find bugs")
    prompt = service.provider.calls[0][0]["content"]
    assert "find bugs" in prompt


@pytest.mark.asyncio
async def test_suggest_filters(service):
    service.provider.response = '{"suggestions": ["status=in_progress"]}'
    result = await service.suggest_filters("context")
    assert result == {"suggestions": ["status=in_progress"]}
    assert service.provider.last_kwargs["temperature"] == 0.2


@pytest.mark.asyncio
async def test_explain_results(service):
    service.provider.response = '{"explanation": "why"}'
    result = await service.explain_results("q", "[1,2]")
    assert result == {"explanation": "why"}
    assert service.provider.last_kwargs["temperature"] == 0.3


@pytest.mark.asyncio
async def test_parse_json_fallback_on_invalid(service):
    # R6-F01: invalid JSON is rejected explicitly, never wrapped as raw_response.
    service.provider.response = "not json"
    with pytest.raises(AIInvalidResponseError):
        await service.parse_natural_language_query("hi")
