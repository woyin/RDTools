"""Tests for D17: persisting test summaries as reviewable drafts."""

import httpx
import pytest
from sqlalchemy import select

from app.ai.service import get_ai_service
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.ai_draft_adoption import AIDraftAdoption


class _StubAI:
    async def chat(self, messages: list[dict[str, str]]) -> str:
        return "通过率 100%，所有核心路径验证完成，无发布阻塞风险。"


@pytest.fixture(autouse=True)
def _stub_ai_service(app_client):
    app_client.dependency_overrides[get_ai_service] = lambda: _StubAI()
    yield
    app_client.dependency_overrides.pop(get_ai_service, None)


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_draft_summary_persists_as_reviewable_ai_draft(db_session, app_client, seed_project):
    """D17: /summary endpoint saves draft to ai_drafts with test_summary kind."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_res = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Summary Draft Run",
        })
        assert run_res.status_code == 201
        rid = run_res.json()["id"]

        # Call summarize
        sum_res = await c.post(f"/api/v1/test-runs/{rid}/summary", json={
            "include_risks": True,
            "include_recommendations": True,
        })
        assert sum_res.status_code == 200
        data = sum_res.json()
        assert data["run_id"] == rid
        assert data["summary"] is not None
        assert data["draft_id"] is not None
        assert data["revision"] == 1
        assert data["adopted"] is False
        draft_id = data["draft_id"]

        # Verify draft exists in DB
        draft = await db_session.get(AIDraft, draft_id)
        assert draft is not None
        assert draft.kind == AIDraftKind.test_summary.value
        assert draft.status == AIDraftStatus.pending.value
        assert draft.source_ref == f"test_run:{rid}"


@pytest.mark.asyncio
async def test_adopt_summary_with_draft_closes_draft_and_writes_receipt(db_session, app_client, seed_project):
    """D17: /summary/adopt with draft_id updates run.summary, accepts draft, writes receipt."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_res = await c.post("/api/v1/test-runs/", json={
            "project_id": pid,
            "name": "Adoption Run",
        })
        rid = run_res.json()["id"]

        sum_res = await c.post(f"/api/v1/test-runs/{rid}/summary", json={
            "include_risks": True,
            "include_recommendations": True,
        })
        draft_id = sum_res.json()["draft_id"]

        # Adopt summary
        adopt_res = await c.post(f"/api/v1/test-runs/{rid}/summary/adopt", json={
            "summary": "经人工确认的正式质量摘要",
            "draft_id": draft_id,
            "expected_revision": 1,
        })
        assert adopt_res.status_code == 200
        run_data = adopt_res.json()
        assert run_data["summary"] == "经人工确认的正式质量摘要"

    # Verify DB state: draft status is accepted and revision incremented
    draft = await db_session.get(AIDraft, draft_id)
    assert draft is not None
    assert draft.status == AIDraftStatus.accepted.value
    assert draft.revision == 2

    # Verify adoption receipt
    receipt_result = await db_session.execute(
        select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
    )
    receipt = receipt_result.scalar_one_or_none()
    assert receipt is not None
    assert receipt.decision is True
