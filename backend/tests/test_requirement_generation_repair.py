"""A bounded content repair never retries infrastructure or authority failures."""
import json

import pytest
from fastapi import HTTPException

from app.ai.providers.base import AIProvider
from app.ai.requirement_generation import RequirementGenerationError
from app.ai.services.requirement_service import RequirementAIService

SOURCE = '关系图标出回路'


def valid():
    return {'protocol_version': 2, 'source_facts': [{'id': 'f1', 'quote': SOURCE}], 'requirements': [{'title': '可见回路', 'type': 'change', 'priority': 'high', 'description': SOURCE, 'reason': '原文', 'clarification_questions': [], 'criteria': [{'text': '关系图显示回路标记', 'certainty': 'fact', 'fact_ids': ['f1'], 'reason': '原文'}]}]}


class SequenceProvider(AIProvider):
    model = 'z.ai/glm-5.3-flash'
    def __init__(self, responses): self.responses, self.calls = responses, []
    async def chat_completion(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        value = self.responses[len(self.calls) - 1]
        if isinstance(value, Exception): raise value
        return json.dumps(value)
    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


def generator(provider, enabled=True):
    service = RequirementAIService(provider=provider)
    service.generation_v2, service.repair_enabled = True, enabled
    return service


@pytest.mark.asyncio
async def test_one_repair_preserves_first_candidate_and_same_budget_options():
    bad = valid(); bad['requirements'][0]['criteria'][0]['fact_ids'] = ['missing']
    provider = SequenceProvider([bad, valid()])
    result = await generator(provider).parse_requirements(SOURCE)
    assert len(provider.calls) == 2
    assert provider.calls[0][1] == provider.calls[1][1]
    assert result['_generation']['content_calls'] == 2
    assert result['_generation']['attempts'][0]['candidate'] == bad
    assert result['_generation']['attempts'][0]['errors']
    assert result['_generation']['attempts'][1]['errors'] == []


@pytest.mark.asyncio
@pytest.mark.parametrize('enabled,count', [(False, 1), (True, 2)])
async def test_invalid_final_result_is_explicit_failure_without_recursive_repair(enabled,count):
    bad = valid(); bad['source_facts'][0]['quote'] = '未提供事实'
    provider = SequenceProvider([bad, bad, valid()])
    with pytest.raises(RequirementGenerationError):
        await generator(provider, enabled).parse_requirements(SOURCE)
    assert len(provider.calls) == count


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', [TimeoutError(), HTTPException(403, '权限撤销'), HTTPException(409, '来源过期'), HTTPException(429, '预算拒绝')])
async def test_external_failures_are_not_content_repaired(failure):
    provider = SequenceProvider([failure, valid()])
    with pytest.raises(type(failure)):
        await generator(provider).parse_requirements(SOURCE)
    assert len(provider.calls) == 1


@pytest.mark.asyncio
async def test_second_call_failure_does_not_trigger_third_call():
    provider = SequenceProvider([{}, TimeoutError(), valid()])
    with pytest.raises(TimeoutError):
        await generator(provider).parse_requirements(SOURCE)
    assert len(provider.calls) == 2


@pytest.mark.asyncio
async def test_repair_reserves_same_project_budget_and_uses_distinct_call_reservations(monkeypatch):
    import uuid
    from app.ai.providers.base import AIUsageContext, current_usage_context
    from unittest.mock import AsyncMock
    contexts, reservations = [], []
    async def reserve(context, messages, options):
        contexts.append(context)
        value = uuid.uuid4()
        reservations.append(value)
        return value
    monkeypatch.setattr('app.ai.budget.reserve_ai_budget', reserve)
    monkeypatch.setattr('app.ai.budget.settle_unreported_ai_budget', AsyncMock())
    monkeypatch.setattr('app.ai.budget.release_ai_budget', AsyncMock())
    monkeypatch.setattr('app.ai.usage.install_usage_observer', lambda provider: None)
    class AccountedProvider(SequenceProvider):
        usage_observer = None
        async def chat_completion(self, messages, **kwargs):
            assert current_usage_context().budget_reservation_id == reservations[-1]
            return await super().chat_completion(messages, **kwargs)
    provider = AccountedProvider([{}, valid()])
    context = AIUsageContext(project_id=uuid.uuid4(), prompt_version='requirement.parse.v6', model_name=provider.model)
    service = RequirementAIService(provider=provider, usage_context=context)
    service.generation_v2 = service.repair_enabled = True
    await service.parse_requirements(SOURCE)
    assert contexts == [context, context]
    assert len(set(reservations)) == 2


@pytest.mark.asyncio
async def test_dependencies_are_content_repaired_and_never_reverse_confirmed_direction():
    result = valid()
    row = result.pop('requirements')[0]
    row.update(id='a', type='story', depends_on=['missing'], story_points=None)
    result['items'] = [row]
    fixed = json.loads(json.dumps(result)); fixed['items'][0]['depends_on'] = []
    provider = SequenceProvider([result, fixed])
    output = await generator(provider).decompose_work_item({'type': 'epic', 'description': SOURCE})
    assert output['items'][0]['depends_on'] == []
    assert output['_generation']['attempts'][0]['errors'] == ['dependencies']


@pytest.mark.asyncio
async def test_second_budget_reservation_rejection_does_not_send_repair(monkeypatch):
    from unittest.mock import AsyncMock
    from app.ai.providers.base import AIUsageContext
    import uuid
    monkeypatch.setattr('app.ai.usage.install_usage_observer', lambda provider: None)
    reserve = AsyncMock(side_effect=[uuid.uuid4(), HTTPException(429, {'code': 'ai_budget_exceeded'})])
    monkeypatch.setattr('app.ai.budget.reserve_ai_budget', reserve)
    monkeypatch.setattr('app.ai.budget.settle_unreported_ai_budget', AsyncMock())
    class BudgetedProvider(SequenceProvider): usage_observer = None
    provider = BudgetedProvider([{}, valid()])
    service = RequirementAIService(provider=provider, usage_context=AIUsageContext(project_id=uuid.uuid4()))
    service.generation_v2 = service.repair_enabled = True
    with pytest.raises(HTTPException) as failure:
        await service.parse_requirements(SOURCE)
    assert failure.value.status_code == 429
    assert len(provider.calls) == 1
    assert reserve.await_count == 2


@pytest.mark.asyncio
async def test_eval_repair_reuses_saved_first_response_with_one_new_call():
    from evals.features.runner import SavedFirstProvider
    from evals.provider import digest
    bad = valid(); bad['requirements'][0]['criteria'][0]['fact_ids'] = ['bad']
    delegate = SequenceProvider([valid()]); delegate.calls = []
    # Evaluation calls have dict records. Keep the content fixture's calls separate.
    class EvalDelegate(AIProvider):
        model = 'z.ai/glm-5.3-flash'
        def __init__(self): self.calls = []
        async def chat_completion(self, messages, **kwargs):
            self.calls.append({'sent': True, 'raw_response': json.dumps(valid())})
            return json.dumps(valid())
        async def stream_completion(self, messages, **kwargs):
            yield await self.chat_completion(messages, **kwargs)
    delegate = EvalDelegate()
    original = {'cases': [{'case_id': 'case', 'input_hash': digest(SOURCE), 'provider_calls': [{'raw_response': json.dumps(bad)}]}]}
    provider = SavedFirstProvider(delegate, original)
    provider.select_case({'id': 'case', 'input': SOURCE})
    result = await generator(provider).parse_requirements(SOURCE)
    assert sum(call['sent'] for call in delegate.calls) == 1
    assert result['_generation']['attempts'][0]['candidate'] == bad


@pytest.mark.asyncio
async def test_source_guard_runs_before_repair_and_stops_second_call():
    from unittest.mock import AsyncMock
    provider = SequenceProvider([{}, valid()])
    service = generator(provider)
    guard = AsyncMock(side_effect=HTTPException(409, '事项已更新'))
    with pytest.raises(HTTPException) as failure:
        await service.parse_requirements(SOURCE, before_repair=guard)
    assert failure.value.status_code == 409
    assert len(provider.calls) == 1
    guard.assert_awaited_once()
