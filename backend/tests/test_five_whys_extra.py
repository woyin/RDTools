"""Extra coverage tests for app.five_whys.router (404s, updates, deletes, participants, AI)."""

import uuid
from types import SimpleNamespace

import httpx
import pytest

import app.ai.service as ai_service_module
from app.five_whys.service import enrich_analysis


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_analysis(c, pid, title="T", problem="P", why_steps=None):
    payload = {"project_id": pid, "title": title, "problem_statement": problem}
    if why_steps is not None:
        payload["why_steps"] = why_steps
    r = await c.post("/api/v1/five-whys/analyses", json=payload)
    assert r.status_code == 201
    return r.json()


@pytest.mark.asyncio
async def test_get_analysis_not_found(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/five-whys/analyses/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "分析记录不存在"


def test_enrich_analysis_serializes_project_id():
    pid = uuid.uuid4()
    fake = SimpleNamespace(
        id=uuid.uuid4(), project_id=pid, title="T", description=None, status="draft",
        problem_statement="P", occurrence_context=None, linked_entity_type=None,
        linked_entity_id=None, root_cause_category=None, root_cause_summary=None,
        ai_summary=None, why_chain=[], actions=[], participants=[],
        created_at=None, updated_at=None,
    )
    assert enrich_analysis(fake)["project_id"] == str(pid)


@pytest.mark.asyncio
async def test_list_analyses_filter_by_status(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await _create_analysis(c, pid, title="Filtered")
        r = await c.get(f"/api/v1/five-whys/projects/{pid}/analyses",
                        params={"status_": "in_progress"})
        assert r.status_code == 200
        assert len(r.json()) == 1
        r = await c.get(f"/api/v1/five-whys/projects/{pid}/analyses",
                        params={"status_": "completed"})
        assert r.status_code == 200
        assert r.json() == []


@pytest.mark.asyncio
async def test_update_analysis_success(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid, title="Before")
        r = await c.put(f"/api/v1/five-whys/analyses/{created['id']}", json={
            "title": "After",
            "status": "completed",
            "problem_statement": "更新后的问题描述",
            "root_cause_category": "process",
            "root_cause_summary": "流程缺失",
        })
        assert r.status_code == 200
        data = r.json()
        assert data["title"] == "After"
        assert data["status"] == "completed"
        assert data["root_cause_category"] == "process"
        assert data["root_cause_summary"] == "流程缺失"


@pytest.mark.asyncio
async def test_update_analysis_not_found(app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.put(f"/api/v1/five-whys/analyses/{uuid.uuid4()}",
                        json={"title": "X"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_why_step_not_found(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.put(
            f"/api/v1/five-whys/analyses/{created['id']}/whys/{uuid.uuid4()}",
            json={"answer": "nope"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "步骤不存在"


@pytest.mark.asyncio
async def test_delete_why_step_success_then_not_found(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(
            c, pid, why_steps=[{"level": 1, "question": "Q", "answer": "A"}]
        )
        step_id = created["why_chain"][0]["id"]
        r = await c.delete(f"/api/v1/five-whys/analyses/{created['id']}/whys/{step_id}")
        assert r.status_code == 204
        # Second delete: step gone -> 404
        r = await c.delete(f"/api/v1/five-whys/analyses/{created['id']}/whys/{step_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_action_success_then_not_found(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.post(f"/api/v1/five-whys/analyses/{created['id']}/actions",
                         json={"title": "修复流程"})
        assert r.status_code == 201
        action_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/five-whys/analyses/{created['id']}/actions/{action_id}",
            json={"title": "修复流程(完成)", "status": "done",
                  "completed_at": "2026-02-01", "priority": "high"},
        )
        assert r.status_code == 200
        data = r.json()
        assert data["title"] == "修复流程(完成)"
        assert data["status"] == "done"

        r = await c.put(
            f"/api/v1/five-whys/analyses/{created['id']}/actions/{uuid.uuid4()}",
            json={"title": "missing"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "纠正措施不存在"


@pytest.mark.asyncio
async def test_delete_action_success_then_not_found(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.post(f"/api/v1/five-whys/analyses/{created['id']}/actions",
                         json={"title": "待删除"})
        action_id = r.json()["id"]
        r = await c.delete(
            f"/api/v1/five-whys/analyses/{created['id']}/actions/{action_id}")
        assert r.status_code == 204
        r = await c.delete(
            f"/api/v1/five-whys/analyses/{created['id']}/actions/{action_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_add_and_remove_participant(app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.post(
            f"/api/v1/five-whys/analyses/{created['id']}/participants",
            json={"user_id": str(seed_user.id), "role": "observer"},
        )
        assert r.status_code == 201
        participant_id = r.json()["id"]

        r = await c.delete(
            f"/api/v1/five-whys/analyses/{created['id']}/participants/{participant_id}")
        assert r.status_code == 204

        # Already removed -> 404
        r = await c.delete(
            f"/api/v1/five-whys/analyses/{created['id']}/participants/{participant_id}")
        assert r.status_code == 404
        assert r.json()["detail"] == "参与者不存在"


@pytest.mark.asyncio
async def test_remove_participant_not_found(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.delete(
            f"/api/v1/five-whys/analyses/{created['id']}/participants/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_ai_suggest_at_level_limit(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(
            c, pid, why_steps=[{"level": 5, "question": "Q5", "answer": "A5"}]
        )
        r = await c.post(f"/api/v1/five-whys/analyses/{created['id']}/ai-suggest")
        assert r.status_code == 200
        data = r.json()
        assert data["suggestion"] is None
        assert "message" in data


@pytest.mark.asyncio
async def test_ai_suggest_with_ai_service(app_client, seed_project, monkeypatch):
    class FakeAI:
        async def chat(self, messages):
            return "为什么代码评审流于形式？"

    monkeypatch.setattr(ai_service_module, "get_ai_service", lambda: FakeAI())
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(
            c, pid, why_steps=[{"level": 1, "question": "Q1", "answer": "A1"}]
        )
        r = await c.post(f"/api/v1/five-whys/analyses/{created['id']}/ai-suggest")
        assert r.status_code == 200
        data = r.json()
        assert data["suggestion"] == "为什么代码评审流于形式？"
        assert data["level"] == 2


@pytest.mark.asyncio
async def test_ai_suggest_empty_ai_result_falls_back(app_client, seed_project, monkeypatch):
    class FakeAI:
        async def chat(self, messages):
            return ""

    monkeypatch.setattr(ai_service_module, "get_ai_service", lambda: FakeAI())
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(c, pid)
        r = await c.post(f"/api/v1/five-whys/analyses/{created['id']}/ai-suggest")
        assert r.status_code == 200
        data = r.json()
        assert data["suggestion"] == "为什么会发生这种情况？"
        assert data["level"] == 1


@pytest.mark.asyncio
async def test_summary_by_root_cause_category(app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await _create_analysis(
            c, pid, why_steps=[{"level": 1, "question": "Q", "answer": "A"}]
        )
        r = await c.put(f"/api/v1/five-whys/analyses/{created['id']}",
                        json={"status": "completed", "root_cause_category": "process"})
        assert r.status_code == 200
        r = await c.get(f"/api/v1/five-whys/projects/{pid}/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_analyses"] == 1
        assert data["by_root_cause_category"] == {"process": 1}
        assert data["by_status"]["completed"] == 1
        assert data["avg_whys_per_analysis"] == 1.0
