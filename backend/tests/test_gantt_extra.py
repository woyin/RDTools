"""Extra Gantt router tests: task get/update/delete 404s, dependency lifecycle."""

import uuid

import httpx
import pytest


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_task(c, project_id: str, title: str) -> dict:
    item = await c.post(
        "/api/v1/work-items/", json={"project_id": project_id, "type": "task", "title": title}
    )
    assert item.status_code == 201, item.text
    r = await c.post("/api/v1/gantt/tasks", json={
        "project_id": project_id,
        "title": title,
        "linked_entity_type": "work_item",
        "linked_entity_id": item.json()["id"],
    })
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_get_task_ok_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with _client(app_client) as c:
        task = await _create_task(c, pid, "Gettable")
        r = await c.get(f"/api/v1/gantt/tasks/{task['id']}")
        assert r.status_code == 200
        assert r.json()["title"] == "Gettable"

        r = await c.get(f"/api/v1/gantt/tasks/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_update_task_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.put(f"/api/v1/gantt/tasks/{uuid.uuid4()}", json={"title": "x"})
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_delete_task_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/gantt/tasks/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_create_dependency_missing_predecessor(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with _client(app_client) as c:
        succ = await _create_task(c, pid, "Successor")
        r = await c.post(
            "/api/v1/gantt/dependencies",
            json={
                "predecessor_id": str(uuid.uuid4()),
                "successor_id": succ["id"],
            },
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "前置任务不存在"


@pytest.mark.asyncio
async def test_delete_dependency_ok_and_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with _client(app_client) as c:
        t1 = await _create_task(c, pid, "Pred")
        t2 = await _create_task(c, pid, "Succ")
        r = await c.post(
            "/api/v1/gantt/dependencies",
            json={"predecessor_id": t1["id"], "successor_id": t2["id"]},
        )
        assert r.status_code == 201, r.text
        dep_id = r.json()["id"]

        r = await c.delete(f"/api/v1/gantt/dependencies/{dep_id}")
        assert r.status_code == 204

        r = await c.delete(f"/api/v1/gantt/dependencies/{uuid.uuid4()}")
        assert r.status_code == 404
