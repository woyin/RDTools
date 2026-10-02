"""The actual API usage context and persisted draft identify the same prompt."""
import httpx
import pytest

from app.ai.providers.e2e_stub import E2EStubProvider
from app.ai.service import AIService, get_ai_service
from app.main import app


@pytest.mark.asyncio
@pytest.mark.parametrize('feature,expected_version', [
    ('create', 'requirement.parse.v8'),
    ('refine', 'requirement.refine.v7'),
    ('decompose', 'requirement.decompose.v10'),
])
async def test_api_usage_attribution_matches_generated_draft(
    app_client, seed_project, monkeypatch, feature, expected_version,
):
    provider = E2EStubProvider()
    contexts = []

    def capture_context(raw_provider, context):
        contexts.append(context)
        return raw_provider

    monkeypatch.setattr('app.ai.providers.base.bind_usage_context', capture_context)
    app.dependency_overrides[get_ai_service] = lambda: AIService(provider=provider)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app_client), base_url='http://testserver') as client:
        if feature == 'create':
            response = await client.post('/api/v1/work-items/intake/drafts/batch', json={
                'project_id': str(seed_project.id), 'raw_text': '按团队筛选成员',
                'source_type': 'manual',
            })
            assert response.status_code == 201, response.text
            drafts = response.json()
        else:
            item = await client.post('/api/v1/work-items/', json={
                'project_id': str(seed_project.id), 'title': '需求事实',
                'type': 'epic' if feature == 'decompose' else 'requirement',
            })
            assert item.status_code == 201, item.text
            endpoint = 'decomposition-drafts' if feature == 'decompose' else 'refinement-drafts'
            response = await client.post(f"/api/v1/work-items/{item.json()['id']}/ai/{endpoint}",
                                         json={'mode': 'children'} if feature == 'decompose' else None)
            assert response.status_code == 200, response.text
            drafts = [response.json()]
    assert contexts and contexts[-1].prompt_version == expected_version
    assert all(draft['prompt_version'] == expected_version for draft in drafts)
