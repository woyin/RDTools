"""Real captured split-22 shape must become legal before draft construction."""
import json

import pytest

from evals.artifacts import existing_artifact
from app.ai.services.requirement_service import RequirementAIService
from app.ai.providers.base import AIProvider


class ReplayProvider(AIProvider):
    model = 'saved-response'
    def __init__(self, output):
        self.output, self.calls = output, 0
    async def chat_completion(self, messages, **kwargs):
        self.calls += 1
        return json.dumps(self.output)
    async def stream_completion(self, messages, **kwargs):
        yield await self.chat_completion(messages, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize('parent_type', ['requirement', 'story', 'bug', 'change', 'task', 'idea', 'decision_follow_up', 'technical_debt'])
async def test_saved_illegal_model_types_are_constructed_as_subtasks(parent_type):
    saved = existing_artifact('docs/verification/2026-10-02-rw03-final-frozen-core.json')
    if saved is None:
        pytest.skip('未提交的评测工件缺失：2026-10-02-rw03-final-frozen-core.json')
    report = json.loads(saved.read_text())
    raw = next(c['output'] for c in report['cases'] if c['case_id'] == 'split-22')
    provider = ReplayProvider(raw)
    result = await RequirementAIService(provider=provider).decompose_work_item({'type': parent_type, 'description': '保存工时返回500，先澄清再修复'})
    assert [r['type'] for r in result['items']] == ['subtask', 'subtask']
    assert result['items'][1]['depends_on'] == [result['items'][0]['id']]
    assert result['_generation']['original_candidate'] == raw
    assert raw['items'][0]['type'] == 'task'
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_subtask_refusal_happens_without_model_call():
    provider = ReplayProvider({'items': []})
    result = await RequirementAIService(provider=provider).decompose_work_item({'type': 'subtask'})
    assert result['items'] == []
    assert provider.calls == 0


@pytest.mark.asyncio
async def test_epic_model_choice_remains_visible_and_illegal_type_is_not_silently_fixed():
    raw = {'items': [{'id': 'a', 'type': 'subtask'}, {'id': 'b', 'type': 'story'}]}
    result = await RequirementAIService(provider=ReplayProvider(raw)).decompose_work_item({'type': 'epic'})
    assert result['items'][0]['type'] == 'subtask'
