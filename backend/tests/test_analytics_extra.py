"""Extra coverage for app.analytics.router: missing-project 404 and the AI
insights endpoint."""

import uuid

import httpx
import pytest

from app.ai.service import get_ai_service
from app.main import app
from app.models.user import UserRole


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_overview_missing_project_is_404_for_admin(db_session, app_client, seed_user):
    seed_user.role = UserRole.admin.value
    await db_session.flush()
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/analytics/projects/{uuid.uuid4()}/overview")
    assert r.status_code == 404
    assert r.json()["detail"] == "项目不存在"


class _StubAI:
    async def chat(self, messages):
        return "项目整体健康，建议优先补齐测试覆盖。"


@pytest.mark.asyncio
async def test_ai_insights_returns_overview_and_insights(
    db_session, app_client, seed_project
):
    app.dependency_overrides[get_ai_service] = lambda: _StubAI()
    try:
        async with await _client(app_client) as c:
            r = await c.post(
                f"/api/v1/analytics/projects/{seed_project.id}/ai-insights"
            )
    finally:
        app.dependency_overrides.pop(get_ai_service, None)

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project_id"] == str(seed_project.id)
    assert body["insights"] == "项目整体健康，建议优先补齐测试覆盖。"
    assert body["overview"]["project"]["id"] == str(seed_project.id)
