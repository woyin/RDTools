"""Extra coverage tests for app/sprints/router.py.

Targets: successful sprint get/update, 404 branches of update/delete,
sprint item update 404, item removal (success + 404), board grouping with
items, _load_sprint 404.
"""

import uuid

import httpx
import pytest

from app.models.sprint import Sprint


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_sprint(c, pid: str, name: str = "Extra Sprint") -> str:
    r = await c.post("/api/v1/sprints/", json={"project_id": pid, "name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_get_sprint_success(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sid = await _create_sprint(c, pid)
        r = await c.get(f"/api/v1/sprints/{sid}")
        assert r.status_code == 200
        assert r.json()["name"] == "Extra Sprint"


@pytest.mark.asyncio
async def test_update_sprint_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sid = await _create_sprint(c, pid)
        r = await c.put(
            f"/api/v1/sprints/{sid}",
            json={
                "name": "改名迭代",
                "goal": "交付核心功能",
                "status": "active",
                "start_date": "2024-01-01",
                "end_date": "2024-01-14",
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["name"] == "改名迭代"
        assert body["goal"] == "交付核心功能"
        assert body["status"] == "active"
        assert body["start_date"] == "2024-01-01"

        r = await c.put(f"/api/v1/sprints/{uuid.uuid4()}", json={"name": "x"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_sprint_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.delete(f"/api/v1/sprints/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_sprint_item_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sid = await _create_sprint(c, pid)
        r = await c.put(
            f"/api/v1/sprints/{sid}/items/{uuid.uuid4()}", json={"status": "done"}
        )
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_remove_sprint_item_success_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        sid = await _create_sprint(c, pid)
        # JR-M09: membership requires a real work item.
        wi = await c.post(
            "/api/v1/work-items/",
            json={"title": "待移除事项", "project_id": pid},
        )
        assert wi.status_code == 201
        r = await c.post(
            f"/api/v1/sprints/{sid}/items",
            json={"work_item_id": wi.json()["id"]},
        )
        assert r.status_code == 201, r.text
        item_id = r.json()["id"]

        r = await c.delete(f"/api/v1/sprints/{sid}/items/{item_id}")
        assert r.status_code == 204

        r = await c.delete(f"/api/v1/sprints/{sid}/items/{item_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_board_groups_items_by_status(db_session, app_client, seed_project):
    # JR-M09: board buckets come from the linked work item status.
    from app.models.sprint import SprintItem
    from app.models.work_item import WorkItem

    sprint = Sprint(
        project_id=seed_project.id, name="看板迭代", status="active"
    )
    db_session.add(sprint)
    await db_session.flush()

    done_wi = WorkItem(
        project_id=seed_project.id,
        title="事项A",
        type="task",
        status="done",
        priority="medium",
        reporter_id=seed_project.owner_id,
    )
    triage_wi = WorkItem(
        project_id=seed_project.id,
        title="事项B",
        type="bug",
        status="needs_triage",
        priority="high",
        reporter_id=seed_project.owner_id,
    )
    db_session.add_all([done_wi, triage_wi])
    await db_session.flush()
    item_a = SprintItem(sprint_id=sprint.id, work_item_id=done_wi.id)
    db_session.add(item_a)
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=triage_wi.id))
    await db_session.commit()

    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/sprints/{sprint.id}/board")
        assert r.status_code == 200
        board = r.json()["board"]
        assert len(board["done"]) == 1
        assert board["done"][0]["id"] == str(item_a.id)
        assert len(board["todo"]) == 1


@pytest.mark.asyncio
async def test_items_endpoints_404_for_missing_sprint(db_session, app_client, seed_project):
    missing = str(uuid.uuid4())
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/sprints/{missing}/items")
        assert r.status_code == 404

        r = await c.get(f"/api/v1/sprints/{missing}/board")
        assert r.status_code == 404
