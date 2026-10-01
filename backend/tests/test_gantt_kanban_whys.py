"""Tests for Gantt Chart, Lean Kanban, and Five Whys APIs."""


import httpx
import pytest
import uuid

from app.models.work_item import WorkItemLink
from app.models.gantt_chart import GanttDependency, GanttTask
from app.models.gantt_mapping import GanttDependencyMapping, GanttTaskMapping



async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


# ===========================================================================
# Gantt Chart Tests
# ===========================================================================

async def _create_work_item_gantt_reference(client, project_id: str, title: str) -> dict:
    item_response = await client.post(
        "/api/v1/work-items/", json={"title": title, "type": "task", "project_id": project_id}
    )
    assert item_response.status_code == 201, item_response.text
    item = item_response.json()
    task_response = await client.post("/api/v1/gantt/tasks", json={
        "project_id": project_id,
        "title": "ignored mirror title",
        "linked_entity_type": "work_item",
        "linked_entity_id": item["id"],
    })
    assert task_response.status_code == 201, task_response.text
    return task_response.json()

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
        assert r.status_code == 409
        assert "事项池创建事项" in r.json()["detail"]
        item = await c.post("/api/v1/work-items/", json={
            "title": "设计阶段", "type": "task", "project_id": pid,
            "start_date": "2026-01-01", "due_date": "2026-01-15",
            "completion_percentage": 50,
        })
        assert item.status_code == 201, item.text
        data = (await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid, "title": "镜像引用", "linked_entity_type": "work_item",
            "linked_entity_id": item.json()["id"],
        })).json()
        assert data["title"] == "设计阶段"
        assert data["progress"] == 0.5


@pytest.mark.asyncio
async def test_gantt_list_tasks(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await _create_work_item_gantt_reference(c, pid, "Task A")
        await _create_work_item_gantt_reference(c, pid, "Task B")
        r = await c.get(f"/api/v1/gantt/projects/{pid}/tasks")
        assert r.status_code == 200
        assert len(r.json()) >= 2


@pytest.mark.asyncio
async def test_gantt_update_task(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        item = await c.post("/api/v1/work-items/", json={"title": "Before", "type": "task", "project_id": pid})
        r = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Before", "linked_entity_type": "work_item", "linked_entity_id": item.json()["id"]})
        task_id = r.json()["id"]
        r = await c.put(f"/api/v1/gantt/tasks/{task_id}", json={"title": "After", "progress": 0.8})
        assert r.status_code == 409
        stored_item = await c.get(f"/api/v1/work-items/{item.json()['id']}")
        assert stored_item.json()["title"] == "Before"


@pytest.mark.asyncio
async def test_gantt_delete_task(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        item = await c.post("/api/v1/work-items/", json={"title": "Delete Me", "type": "task", "project_id": pid})
        r = await c.post("/api/v1/gantt/tasks", json={"project_id": pid, "title": "Delete Me", "linked_entity_type": "work_item", "linked_entity_id": item.json()["id"]})
        task_id = r.json()["id"]
        r = await c.delete(f"/api/v1/gantt/tasks/{task_id}")
        assert r.status_code == 409
        assert (await c.get(f"/api/v1/work-items/{item.json()['id']}")).status_code == 200


@pytest.mark.asyncio
async def test_gantt_dependency(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await _create_work_item_gantt_reference(c, pid, "Task 1")
        r2 = await _create_work_item_gantt_reference(c, pid, "Task 2")
        id1, id2 = r1["id"], r2["id"]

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
async def test_gantt_projects_canonical_work_item_block_direction(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        blocker = (await c.post(
            "/api/v1/work-items/", json={"title": "Blocker", "project_id": pid}
        )).json()
        dependent = (await c.post(
            "/api/v1/work-items/", json={"title": "Dependent", "project_id": pid}
        )).json()
        gantt_blocker = (await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid,
            "title": "Blocker timeline row",
            "linked_entity_type": "work_item",
            "linked_entity_id": blocker["id"],
        })).json()
        gantt_dependent = (await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid,
            "title": "Dependent timeline row",
            "linked_entity_type": "work_item",
            "linked_entity_id": dependent["id"],
        })).json()

        created = await c.post("/api/v1/gantt/dependencies", json={
            "predecessor_id": gantt_blocker["id"],
            "successor_id": gantt_dependent["id"],
            "dep_type": "finish_to_start",
        })
        assert created.status_code == 201, created.text
        assert created.json()["origin"] == "work_item_link"

        listed = await c.get(f"/api/v1/gantt/projects/{pid}/dependencies")
        projected = [dep for dep in listed.json() if dep["origin"] == "work_item_link"]
        assert len(projected) == 1
        assert projected[0]["predecessor_id"] == gantt_blocker["id"]
        assert projected[0]["successor_id"] == gantt_dependent["id"]

        timeline = await c.get(f"/api/v1/gantt/projects/{pid}/timeline")
        projected_timeline = [
            dep for dep in timeline.json()["dependencies"]
            if dep["origin"] == "work_item_link"
        ]
        assert len(projected_timeline) == 1
        reverse_cycle = await c.post("/api/v1/gantt/dependencies", json={
            "predecessor_id": gantt_dependent["id"],
            "successor_id": gantt_blocker["id"],
        })
        assert reverse_cycle.status_code == 409

        removed = await c.delete(f"/api/v1/gantt/dependencies/{created.json()['id']}")
        assert removed.status_code == 204
        assert await db_session.get(WorkItemLink, uuid.UUID(created.json()["id"])) is None


@pytest.mark.asyncio
async def test_gantt_timeline(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        item = await c.post("/api/v1/work-items/", json={
            "project_id": pid, "title": "Timeline Task", "type": "task",
            "start_date": "2026-01-01", "due_date": "2026-01-31",
        })
        await c.post("/api/v1/gantt/tasks", json={
            "project_id": pid, "title": "Timeline Task", "linked_entity_type": "work_item",
            "linked_entity_id": item.json()["id"],
        })
        r = await c.get(f"/api/v1/gantt/projects/{pid}/timeline")
        assert r.status_code == 200
        data = r.json()
        assert "tasks" in data
        assert "dependencies" in data


@pytest.mark.asyncio
async def test_gantt_migration_report_lists_unmapped_rows(
    db_session, app_client, seed_project
):
    legacy_task = GanttTask(
        project_id=seed_project.id,
        title="未映射的旧汇总",
        task_type="summary",
        status="on_hold",
    )
    db_session.add(legacy_task)
    await db_session.flush()
    db_session.add(GanttTaskMapping(
        project_id=seed_project.id,
        legacy_task_id=legacy_task.id,
        target_entity_type=None,
        target_entity_id=None,
        mapping_status="unmapped",
        notes="旧关联无效",
    ))
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.get(
            f"/api/v1/gantt/projects/{seed_project.id}/migration-report"
        )
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["tasks"]["total"] == 1
    assert report["tasks"]["unmapped"] == 1
    assert report["tasks"]["items"][0]["legacy_id"] == str(legacy_task.id)
    assert report["tasks"]["items"][0]["notes"] == "旧关联无效"
    assert report["dependencies"]["total"] == 0


@pytest.mark.asyncio
async def test_legacy_dependency_remains_read_only_compatibility_data(
    db_session, app_client, seed_project
):
    first = GanttTask(project_id=seed_project.id, title="旧任务一")
    second = GanttTask(project_id=seed_project.id, title="旧任务二")
    db_session.add_all([first, second])
    await db_session.flush()
    dependency = GanttDependency(
        predecessor_id=first.id,
        successor_id=second.id,
        dep_type="start_to_start",
        lag_days=1,
    )
    db_session.add(dependency)
    await db_session.flush()
    db_session.add(GanttDependencyMapping(
        project_id=seed_project.id,
        legacy_dependency_id=dependency.id,
        work_item_link_id=None,
        mapping_status="compatibility_only",
        notes="约束不支持投影",
    ))
    await db_session.flush()

    async with await _client(app_client) as c:
        response = await c.delete(f"/api/v1/gantt/dependencies/{dependency.id}")
    assert response.status_code == 409
    assert await db_session.get(GanttDependency, dependency.id) is not None


@pytest.mark.asyncio
async def test_gantt_reorder(db_session, app_client, seed_user, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await _create_work_item_gantt_reference(c, pid, "A")
        r2 = await _create_work_item_gantt_reference(c, pid, "B")
        id1, id2 = r1["id"], r2["id"]
        r = await c.put("/api/v1/gantt/projects/reorder-tasks", json={
            "items": [{"id": id1, "sort_order": 1}, {"id": id2, "sort_order": 0}]
        })
        assert r.status_code == 409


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
            "name": "Review", "status_key": "needs_validation", "wip_limit": 3,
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
