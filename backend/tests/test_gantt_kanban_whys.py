"""Tests for Gantt Chart, Lean Kanban, and Five Whys APIs."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ===========================================================================
# Gantt Chart Tests
# ===========================================================================

@pytest.mark.asyncio
async def test_gantt_create_task(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid,
            "title": "设计阶段",
            "task_type": "summary",
            "start_date": "2026-01-01",
            "end_date": "2026-01-15",
            "progress": 0.5,
        })
        assert r.status_code == 201
        data = r.json()
        assert data["title"] == "设计阶段"
        assert data["progress"] == 0.5


@pytest.mark.asyncio
async def test_gantt_list_tasks(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Task A"})
        await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Task B"})
        r = await c.get(f"/api/v1/gantt/projects/{pid}/tasks")
        assert r.status_code == 200
        assert len(r.json()) >= 2


@pytest.mark.asyncio
async def test_gantt_update_task(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Before"})
        task_id = r.json()["id"]
        r = await c.put(f"/api/v1/gantt/tasks/{task_id}", json={"title": "After", "progress": 0.8})
        assert r.status_code == 200
        assert r.json()["title"] == "After"
        assert r.json()["progress"] == 0.8


@pytest.mark.asyncio
async def test_gantt_delete_task(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Delete Me"})
        task_id = r.json()["id"]
        r = await c.delete(f"/api/v1/gantt/tasks/{task_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_gantt_dependency(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Task 1"})
        r2 = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Task 2"})
        id1, id2 = r1.json()["id"], r2.json()["id"]

        # Create dependency
        r = await c.post("/api/v1/gantt/dependencies", json={
            "predecessor_id": id1, "successor_id": id2, "dep_type": "finish_to_start",
        })
        assert r.status_code == 201

        # Self-dependency should fail
        r = await c.post("/api/v1/gantt/dependencies", json={
            "predecessor_id": id1, "successor_id": id1,
        })
        assert r.status_code == 400

        # List dependencies
        r = await c.get(f"/api/v1/gantt/projects/{pid}/dependencies")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_gantt_timeline(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid, "title": "Timeline Task",
            "start_date": "2026-01-01", "end_date": "2026-01-31",
        })
        r = await c.get(f"/api/v1/gantt/projects/{pid}/timeline")
        assert r.status_code == 200
        data = r.json()
        assert "tasks" in data
        assert "dependencies" in data


@pytest.mark.asyncio
async def test_gantt_reorder(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "A", "sort_order": 0})
        r2 = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "B", "sort_order": 1})
        id1, id2 = r1.json()["id"], r2.json()["id"]
        r = await c.put("/api/v1/gantt/projects/reorder-tasks", json={
            "items": [{"id": id1, "sort_order": 1}, {"id": id2, "sort_order": 0}]
        })
        assert r.status_code == 200


# ===========================================================================
# Lean Kanban Tests
# ===========================================================================

@pytest.mark.asyncio
async def test_kanban_create_board(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={
            "name": "Test Board",
            "project_id": pid,
            "board_type": "project",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["name"] == "Test Board"


@pytest.mark.asyncio
async def test_kanban_list_boards(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/kanban/boards", json={"name": "Board 1", "project_id": pid})
        r = await c.get("/api/v1/kanban/boards", params={"project_id": pid})
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_kanban_get_board(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={"name": "Detail Board", "project_id": pid})
        board_id = r.json()["id"]
        r = await c.get(f"/api/v1/kanban/boards/{board_id}")
        assert r.status_code == 200
        data = r.json()
        assert data["name"] == "Detail Board"
        assert len(data["columns"]) >= 1  # Default columns


@pytest.mark.asyncio
async def test_kanban_update_board(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={"name": "Before", "project_id": pid})
        board_id = r.json()["id"]
        r = await c.put(f"/api/v1/kanban/boards/{board_id}", json={"name": "After"})
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_kanban_delete_board(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={"name": "Delete", "project_id": pid})
        board_id = r.json()["id"]
        r = await c.delete(f"/api/v1/kanban/boards/{board_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_kanban_add_column(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={"name": "Col Board", "project_id": pid})
        board_id = r.json()["id"]
        r = await c.post(f"/api/v1/kanban/boards/{board_id}/columns", json={
            "name": "Review", "status_key": "in_review", "wip_limit": 3,
        })
        assert r.status_code == 201


@pytest.mark.asyncio
async def test_kanban_metrics(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/kanban/boards", json={"name": "Metrics Board", "project_id": pid})
        board_id = r.json()["id"]
        r = await c.get(f"/api/v1/kanban/boards/{board_id}/metrics", params={"days": 30})
        assert r.status_code == 200
        data = r.json()
        assert "avg_cycle_time_days" in data
        assert "avg_lead_time_days" in data
        assert "throughput_items" in data


# ===========================================================================
# Five Whys Tests
# ===========================================================================

@pytest.mark.asyncio
async def test_whys_create_analysis(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid,
            "title": "延迟分析",
            "problem_statement": "Sprint交付连续延迟两周",
        })
        assert r.status_code == 201
        data = r.json()
        assert data["title"] == "延迟分析"
        assert data["status"] == "in_progress"
        assert data["problem_statement"] == "Sprint交付连续延迟两周"


@pytest.mark.asyncio
async def test_whys_list_analyses(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "A1", "problem_statement": "P1",
        })
        r = await c.get(f"/api/v1/five-whys/projects/{pid}/analyses")
        assert r.status_code == 200
        assert len(r.json()) >= 1


@pytest.mark.asyncio
async def test_whys_add_why_steps(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "Why Test", "problem_statement": "Bug频繁出现",
        })
        analysis_id = r.json()["id"]

        # Add why steps
        for level in range(1, 4):
            r = await c.post(f"/api/v1/five-whys/analyses/{analysis_id}/whys", json={
                "level": level,
                "question": f"为什么Bug多？({level})",
                "answer": f"因为原因{level}" if level > 1 else "代码质量不够",
            })
            assert r.status_code == 201

        # Verify detail
        r = await c.get(f"/api/v1/five-whys/analyses/{analysis_id}")
        data = r.json()
        assert len(data["why_chain"]) == 3


@pytest.mark.asyncio
async def test_whys_update_why_step(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "Update Why", "problem_statement": "P",
            "why_steps": [{"level": 1, "question": "Q1", "answer": "A1"}],
        })
        analysis_id = r.json()["id"]
        step_id = r.json()["why_chain"][0]["id"]

        r = await c.put(f"/api/v1/five-whys/analyses/{analysis_id}/whys/{step_id}", json={
            "answer": "Updated answer", "is_root_cause": True,
        })
        assert r.status_code == 200


@pytest.mark.asyncio
async def test_whys_add_action(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "Action Test", "problem_statement": "P",
        })
        analysis_id = r.json()["id"]

        r = await c.post(f"/api/v1/five-whys/analyses/{analysis_id}/actions", json={
            "title": "加强代码审查",
            "priority": "high",
            "due_date": "2026-02-01",
        })
        assert r.status_code == 201

        # Verify
        r = await c.get(f"/api/v1/five-whys/analyses/{analysis_id}")
        assert len(r.json()["actions"]) == 1


@pytest.mark.asyncio
async def test_whys_ai_suggest(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "AI Test", "problem_statement": "系统响应慢",
            "why_steps": [{"level": 1, "question": "为什么慢？", "answer": "数据库查询慢"}],
        })
        analysis_id = r.json()["id"]
        r = await c.post(f"/api/v1/five-whys/analyses/{analysis_id}/ai-suggest")
        assert r.status_code == 200
        data = r.json()
        assert "suggestion" in data
        assert "level" in data


@pytest.mark.asyncio
async def test_whys_project_summary(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "Summary Test", "problem_statement": "P",
        })
        r = await c.get(f"/api/v1/five-whys/projects/{pid}/summary")
        assert r.status_code == 200
        data = r.json()
        assert data["total_analyses"] >= 1
        assert "by_status" in data


@pytest.mark.asyncio
async def test_whys_delete_analysis(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/five-whys/analyses", json={
            "project_id": pid, "title": "Delete Me", "problem_statement": "P",
        })
        analysis_id = r.json()["id"]
        r = await c.delete(f"/api/v1/five-whys/analyses/{analysis_id}")
        assert r.status_code == 204
