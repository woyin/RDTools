"""The LIVE harness must use today's HTTP contracts, even with offline stubs."""
import json
import re

import pytest

from evals.smoke.ai_smoke import _call_paths


def _first_item_id(prompt: str) -> str:
    """The citation id the model is allowed to reference, read back from the prompt."""
    catalog = re.search(r'"citation_reference_items":\s*\[\s*\{[^}]*"id":\s*"([^"]+)"', prompt)
    assert catalog, prompt[:400]
    return catalog.group(1)


@pytest.mark.asyncio
async def test_smoke_paths_follow_current_project_contract(app_client, seed_user, seed_project, db_session, monkeypatch):
    import app.core.database
    from app.ai.providers.e2e_stub import E2EStubProvider
    from app.ai.service import AIService, get_ai_service

    class SmokeStub(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            prompt = " ".join(message.get("content", "") for message in messages)
            if '项目报告编辑' in prompt:
                # R8-R01: the narrative may only reference numbers through
                # placeholders; the LIVE contract requires a rendered narrative.
                return json.dumps({
                    'summary': '本期共有 {{metrics.visible_work_item_count}} 项可见事项。',
                    'highlights': [{
                        # No vague quantifier (一条/一项): those are numbers too,
                        # which the narrative contract refuses.
                        'text': '存在处于进行中的事项，实际工时 {{metrics.work_hours.actual_hours}}。',
                        'work_item_ids': [_first_item_id(prompt)],
                    }],
                    'risks': [],
                    'next_steps': [],
                })
            if '回归测试' in prompt:
                # E2EStubProvider has no canned answer for the generic assistant
                # prompt; supply one so the offline smoke path stays real (R6-F01
                # removed the stub's fabricated-generic-answer fallback).
                return '回归测试用于确认既有功能在改动后仍然正确。'
            return await super().chat_completion(messages, **kwargs)

    app_client.dependency_overrides[get_ai_service] = lambda: AIService(SmokeStub())
    # 后台 worker 不走 DI：它直接构造 app.ai.service.AIService，同样指向桩实现。
    monkeypatch.setattr('app.ai.service.AIService', lambda: AIService(SmokeStub()))

    # The placeholder contract only means something when the project has items
    # to report on, so give it one (with a number-free title, like production).
    from app.models.work_item import WorkItem

    db_session.add(WorkItem(
        project_id=seed_project.id, number=1, title="冒烟事项",
        type="bug", status="in_progress", priority="high", owner_id=seed_user.id,
    ))
    await db_session.flush()

    class SharedSession:
        async def __aenter__(self): return db_session
        async def __aexit__(self, *args): return False

    monkeypatch.setattr(app.core.database, 'async_session', SharedSession)
    results, _ = await _call_paths(seed_user, seed_project)
    assert len(results) == 4
    assert all(result.ok for result in results), [(result.name, result.http_status, result.detail) for result in results]
    assert results[-1].name == 'POST /ai/project-reports/drafts'
