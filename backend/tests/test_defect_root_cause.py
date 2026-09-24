"""Tests for D20: evidence-linked defect root cause drafts and reviewed adoption."""

import httpx
import pytest

from app.ai.service import get_ai_service
from app.models.ai_draft import AIDraft, AIDraftStatus


class _StubAI:
    async def chat(self, messages: list[dict[str, str]]) -> str:
        return "数据库连接池泄露导致排队超时。建议增加连接释放重试与连接存活检测。"


@pytest.fixture(autouse=True)
def _stub_ai_service(app_client):
    app_client.dependency_overrides[get_ai_service] = lambda: _StubAI()
    yield
    app_client.dependency_overrides.pop(get_ai_service, None)


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_defect_root_cause_draft_lifecycle(db_session, app_client, seed_project):
    """D20: Generate root cause draft with facts/hypotheses and adopt atomically into work item."""
    pid = str(seed_project.id)

    async with await _client(app_client) as c:
        # 1. Create a defect work item
        wi_res = await c.post("/api/v1/work-items/", json={
            "project_id": pid,
            "title": "登录失败频繁超时",
            "type": "bug",
            "description": "用户在高并发情况下遭遇超时",
        })
        assert wi_res.status_code == 201
        wi_id = wi_res.json()["id"]

        # 2. Generate root cause draft
        draft_res = await c.post("/api/v1/defect-analysis/root-cause-drafts", json={
            "work_item_id": wi_id,
            "logs": "connection pool exhausted at pool.acquire()",
            "steps_to_reproduce": "并发发起 50 次并发请求",
        })
        assert draft_res.status_code == 200
        draft_data = draft_res.json()
        draft_id = draft_data["draft_id"]
        assert draft_data["status"] == "pending"
        assert len(draft_data["facts"]) >= 1
        assert "数据库连接池泄露" in draft_data["root_cause"]

        # 3. Adopt root cause draft with human review
        adopt_res = await c.post(f"/api/v1/defect-analysis/root-cause-drafts/{draft_id}/adopt", json={
            "draft_id": draft_id,
            "expected_revision": 1,
            "root_cause": "连接池参数过小且未及时回收入池",
            "remediation_plan": "调整 max_overflow=20 并设置 pool_recycle=1800",
        })
        assert adopt_res.status_code == 200
        assert adopt_res.json()["receipt_id"] is not None

        # 4. Check WorkItem was updated with reviewed analysis
        get_wi = await c.get(f"/api/v1/work-items/{wi_id}")
        assert get_wi.status_code == 200
        wi_updated = get_wi.json()
        assert "经审阅采纳的根本原因分析" in wi_updated["description"]
        assert "调整 max_overflow=20" in wi_updated["description"]

        # 5. Check draft is accepted
        draft = await db_session.get(AIDraft, draft_id)
        assert draft is not None
        assert draft.status == AIDraftStatus.accepted.value
