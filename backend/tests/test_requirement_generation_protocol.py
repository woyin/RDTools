"""Single-call provenance contract, legacy adapter and fail-closed boundaries."""
import json

import pytest

from app.ai.services.requirement_service import RequirementAIService
from app.ai.providers.base import AIProvider
from app.ai.requirement_generation import RequirementGenerationError


class ProtocolProvider(AIProvider):
    model = 'z.ai/glm-5.3-flash'
    def __init__(self, result):
        self.result, self.messages, self.options = result, [], []
    async def chat_completion(self, messages, **kwargs):
        self.messages.append(messages)
        self.options.append(kwargs)
        return json.dumps(self.result)
    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


def candidate():
    return {'protocol_version': 2, 'source_facts': [{'id': 'f1', 'quote': '关系图标出回路'}, {'id': 'f2', 'quote': '阻止保存'}],
            'requirements': [{'title': '回路保护', 'description': '关系图标出回路并阻止保存', 'type': 'change', 'priority': 'high', 'reason': '来源', 'clarification_questions': [],
                              'criteria': [{'text': '关系图中可见回路标记', 'fact_ids': ['f1'], 'certainty': 'fact', 'reason': '原文标出'},
                                           {'text': '存在回路时不能保存', 'fact_ids': ['f2'], 'certainty': 'fact', 'reason': '原文阻止'},
                                           {'text': '重载后仍显示标记', 'fact_ids': [], 'certainty': 'assumption', 'reason': '范围未知'}]}]}


def service(provider):
    result = RequirementAIService(provider=provider)
    result.generation_v2 = True
    result.repair_enabled = False
    return result


@pytest.mark.asyncio
async def test_protocol_separates_input_and_projects_only_confirmed_facts():
    provider = ProtocolProvider(candidate())
    result = await service(provider).parse_requirements('关系图标出回路并阻止保存')
    assert [m['role'] for m in provider.messages[0]] == ['system', 'user']
    assert '关系图标出回路并阻止保存' not in provider.messages[0][0]['content']
    assert '重载' not in result['requirements'][0]['acceptance_criteria']
    metadata = result['requirements'][0]['provenance']
    assert 'text' not in metadata['criteria'][0]  # Stored criterion text has only one authority.
    assert metadata['pending_criteria'][0]['certainty'] == 'assumption'
    assert len(provider.messages) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('fault', ['quote', 'reference', 'coverage', 'version'])
async def test_invalid_provenance_is_rejected(fault):
    output = candidate()
    if fault == 'quote': output['source_facts'][0]['quote'] = '仅管理员可操作'
    if fault == 'reference': output['requirements'][0]['criteria'][0]['fact_ids'] = ['unknown']
    if fault == 'coverage': output['requirements'][0]['criteria'].pop(1)
    if fault == 'version': output.pop('protocol_version')
    with pytest.raises(RequirementGenerationError):
        await service(ProtocolProvider(output)).parse_requirements('关系图标出回路并阻止保存')


@pytest.mark.asyncio
async def test_saved_smoke_refinement_canonical_list_is_adapted_without_changing_claims():
    from pathlib import Path
    report = json.loads(Path('../docs/verification/2026-10-02-qi05-smoke-low.json').read_text())
    for case_id in ('refine-01', 'refine-15'):
        row = next(row for row in report['cases'] if row['case_id'] == case_id)
        original = json.loads(row['provider_calls'][0]['raw_response'])
        raw_criteria = original['suggestions']['criteria']
        quote = original['source_facts'][0]['quote']
        description = '用户可通过邮箱验证码找回账号' if case_id == 'refine-01' else '依赖图标出循环依赖并阻止保存'
        result = await service(ProtocolProvider(original)).refine_work_item({'title': quote, 'description': description, 'type': 'requirement'})
        assert result['suggestions']['acceptance_criteria']['value'] == '\n'.join(c['text'] for c in raw_criteria)
        assert result['_generation']['protocol_assignments']
        assert result['_generation']['attempts'][0]['candidate'] == original
