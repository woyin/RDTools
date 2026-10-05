"""The LIVE harness must use today's HTTP contracts, even with offline stubs."""
import json

import pytest

from evals.smoke.ai_smoke import _call_paths


@pytest.mark.asyncio
async def test_smoke_paths_follow_current_project_contract(app_client, seed_user, seed_project, db_session, monkeypatch):
    import app.core.database
    from app.ai.providers.e2e_stub import E2EStubProvider
    from app.ai.service import AIService, get_ai_service

    class SmokeStub(E2EStubProvider):
        async def chat_completion(self, messages, **kwargs):
            prompt = " ".join(message.get("content", "") for message in messages)
            if '项目报告编辑' in prompt:
                return json.dumps({'summary': '暂无事项进展可供分析。', 'highlights': [], 'risks': [], 'next_steps': []})
            if '回归测试' in prompt:
                # E2EStubProvider has no canned answer for the generic assistant
                # prompt; supply one so the offline smoke path stays real (R6-F01
                # removed the stub's fabricated-generic-answer fallback).
                return '回归测试用于确认既有功能在改动后仍然正确。'
            return await super().chat_completion(messages, **kwargs)

    app_client.dependency_overrides[get_ai_service] = lambda: AIService(SmokeStub())
    # 后台 worker 不走 DI：它直接构造 app.ai.service.AIService，同样指向桩实现。
    monkeypatch.setattr('app.ai.service.AIService', lambda: AIService(SmokeStub()))

    class SharedSession:
        async def __aenter__(self): return db_session
        async def __aexit__(self, *args): return False

    monkeypatch.setattr(app.core.database, 'async_session', SharedSession)
    results, _ = await _call_paths(seed_user, seed_project)
    assert len(results) == 4
    assert all(result.ok for result in results), [(result.name, result.http_status, result.detail) for result in results]
    assert results[-1].name == 'POST /ai/project-reports/drafts'
