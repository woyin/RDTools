"""A fenced JSON completion is data; prose or truncation stays invalid."""
from unittest.mock import AsyncMock

import pytest

from app.ai.providers.base import AIInvalidResponseError, AIProvider
from app.ai.services.analysis_service import AnalysisAIService
from app.ai.services.base import BaseAIService


class FixtureProvider(AIProvider):
    async def chat_completion(self, messages, **kwargs):
        return '```json\n{"recommendations": [], "best_match": null}\n```'

    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


@pytest.mark.parametrize('raw', ['```json\n{"ok": true}\n```', '```\n{"ok": true}\n```'])
def test_complete_json_code_block_is_accepted(raw):
    assert BaseAIService(provider=FixtureProvider())._parse_json(raw) == {'ok': True}


@pytest.mark.parametrize('raw', ['说明：```json\n{"ok": true}\n```', '```json\n{"ok":',
                                 '```json\n{"ok": true}\n```\n额外说明'])
def test_prose_or_incomplete_json_remains_invalid(raw):
    # R6-F01: prose or truncated output is rejected explicitly rather than
    # wrapped in a {"raw_response": ...} object that looks like a result.
    with pytest.raises(AIInvalidResponseError) as excinfo:
        BaseAIService(provider=FixtureProvider())._parse_json(raw)
    assert excinfo.value.code
    assert excinfo.value.message


@pytest.mark.asyncio
async def test_assignment_allows_budget_for_complete_structured_response():
    provider = FixtureProvider()
    provider.chat_completion = AsyncMock(wraps=provider.chat_completion)
    result = await AnalysisAIService(provider=provider).suggest_assignment('账号找回', '[]')
    assert result['recommendations'] == []
    assert provider.chat_completion.call_args.kwargs['max_tokens'] >= 2048


@pytest.mark.asyncio
@pytest.mark.parametrize('response', ['{"summary":"no duplicates"}', '```json\n{"duplicates":'])
async def test_invalid_duplicate_response_is_not_a_successful_empty_result(db_session, seed_project, seed_user, response):
    from fastapi import HTTPException
    from app.ai.services.mutating_service import MutatingAIService
    from app.models.work_item import WorkItem
    db_session.add(WorkItem(title='已有事项', project_id=seed_project.id, reporter_id=seed_user.id))
    await db_session.flush()
    provider = FixtureProvider()
    provider.chat_completion = AsyncMock(return_value=response)
    with pytest.raises(HTTPException) as failure:
        await MutatingAIService(provider=provider, db=db_session).detect_duplicates('新事项', str(seed_project.id))
    assert failure.value.status_code == 502
    assert failure.value.detail['code'] == 'ai_invalid_duplicate_response'


@pytest.mark.asyncio
async def test_glm_structured_service_requests_json_and_low_reasoning():
    provider = FixtureProvider()
    provider.model = 'z.ai/glm-5.3-flash'
    provider.chat_completion = AsyncMock(wraps=provider.chat_completion)
    await AnalysisAIService(provider=provider).suggest_assignment('账号找回', '[]')
    options = provider.chat_completion.call_args.kwargs
    assert options['response_format'] == {'type': 'json_object'}
    assert options['reasoning_effort'] == 'low'


@pytest.mark.asyncio
@pytest.mark.parametrize('model,forward_effort', [('glm-5.3-flash', True), ('test', False)])
async def test_openai_adapter_forwards_explicit_structured_options(model, forward_effort):
    from types import SimpleNamespace
    from openai.types.chat import ChatCompletion
    from app.ai.providers.openai_provider import OpenAIProvider
    from app.core.config import OpenAIProviderConfig
    response = ChatCompletion(id='test', object='chat.completion', created=0, model='test',
                              choices=[{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '{"ok":true}'}}])
    create = AsyncMock(return_value=response)
    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    provider = OpenAIProvider(OpenAIProviderConfig(api_key='test', model=model), client=client)
    await provider.chat_completion([{'role': 'user', 'content': 'JSON'}],
                                   response_format={'type': 'json_object'}, reasoning_effort='low')
    assert create.call_args.kwargs['response_format'] == {'type': 'json_object'}
    # reasoning_effort is forwarded only for models whose reasoning it bounds;
    # routed reasoning models spend it from max_tokens and truncate content.
    if forward_effort:
        assert create.call_args.kwargs['reasoning_effort'] == 'low'
    else:
        assert 'reasoning_effort' not in create.call_args.kwargs
    await provider.chat_completion([{'role': 'user', 'content': 'plain chat'}])
    assert 'response_format' not in create.call_args.kwargs
    assert 'reasoning_effort' not in create.call_args.kwargs
