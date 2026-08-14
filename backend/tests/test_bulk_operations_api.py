"""Bulk operations and sub-task API tests."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_bulk_create(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/bulk", json={
            "project_id": pid,
            "create": [
                {"title": "Bulk Task 1", "type": "task"},
                {"title": "Bulk Task 2", "type": "bug"},
                {"title": "Bulk Task 3", "type": "task"},
            ],
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body["created"]) == 3
        assert len(body["errors"]) == 0


@pytest.mark.asyncio
async def test_bulk_update(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create two items
        r1 = await c.post("/api/v1/work-items/", json={"title": "U1", "project_id": pid})
        r2 = await c.post("/api/v1/work-items/", json={"title": "U2", "project_id": pid})
        id1 = r1.json()["id"]
        id2 = r2.json()["id"]

        r = await c.post("/api/v1/work-items/bulk", json={
            "update": [
                {"id": id1, "title": "U1 Updated"},
                {"id": id2, "title": "U2 Updated"},
            ],
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body["updated"]) == 2
        assert body["updated"][0]["title"] == "U1 Updated"


@pytest.mark.asyncio
async def test_bulk_update_status_uses_transition_rules_and_revision(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={"title": "Status update", "project_id": pid})
        item = created.json()

        response = await c.post(
            "/api/v1/work-items/bulk",
            json={
                "update": [
                    {
                        "id": item["id"],
                        "status": "needs_review",
                        "expected_revision": item["revision"],
                    }
                ]
            },
        )

        assert response.status_code == 200
        assert response.json()["updated"][0]["status"] == "needs_review"
        assert response.json()["updated"][0]["revision"] == 2

        rejected = await c.post(
            "/api/v1/work-items/bulk",
            json={"update": [{"id": item["id"], "status": "in_progress"}]},
        )
        assert rejected.status_code == 200
        assert rejected.json()["updated"] == []
        assert rejected.json()["errors"][0]["code"] == "invalid_transition"


@pytest.mark.asyncio
async def test_bulk_delete(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await c.post("/api/v1/work-items/", json={"title": "D1", "project_id": pid})
        r2 = await c.post("/api/v1/work-items/", json={"title": "D2", "project_id": pid})
        id1 = r1.json()["id"]
        id2 = r2.json()["id"]

        r = await c.post("/api/v1/work-items/bulk", json={
            "delete": [
                {"id": id1},
                {"id": id2},
            ],
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body["deleted"]) == 2
        assert id1 in body["deleted"]
        assert id2 in body["deleted"]


@pytest.mark.asyncio
async def test_bulk_status_update(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await c.post("/api/v1/work-items/", json={"title": "S1", "project_id": pid})
        r2 = await c.post("/api/v1/work-items/", json={"title": "S2", "project_id": pid})
        id1 = r1.json()["id"]
        id2 = r2.json()["id"]

        # Transition both to ready_for_planning
        r = await c.put("/api/v1/work-items/bulk/status", json={
            "ids": [id1, id2],
            "status": "ready_for_planning",
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body) == 2
        assert all(item["status"] == "ready_for_planning" for item in body)


@pytest.mark.asyncio
async def test_get_children(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create parent
        r = await c.post("/api/v1/work-items/", json={
            "title": "Parent", "project_id": pid,
        })
        parent_id = r.json()["id"]

        # Create children
        r1 = await c.post("/api/v1/work-items/", json={
            "title": "Child 1", "project_id": pid, "parent_id": parent_id,
        })
        r2 = await c.post("/api/v1/work-items/", json={
            "title": "Child 2", "project_id": pid, "parent_id": parent_id,
        })

        r = await c.get(f"/api/v1/work-items/{parent_id}/children")
        assert r.status_code == 200
        children = r.json()
        assert len(children) == 2
        titles = {c["title"] for c in children}
        assert titles == {"Child 1", "Child 2"}


@pytest.mark.asyncio
async def test_get_tree(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Parent
        r = await c.post("/api/v1/work-items/", json={
            "title": "Root", "project_id": pid,
        })
        root_id = r.json()["id"]

        # Children
        r1 = await c.post("/api/v1/work-items/", json={
            "title": "Child A", "project_id": pid, "parent_id": root_id,
        })
        child_a_id = r1.json()["id"]

        # Grandchild
        await c.post("/api/v1/work-items/", json={
            "title": "Grandchild A1", "project_id": pid, "parent_id": child_a_id,
        })

        r = await c.get(f"/api/v1/work-items/{root_id}/tree")
        assert r.status_code == 200
        tree = r.json()
        assert len(tree) == 3
        titles = {item["title"] for item in tree}
        assert titles == {"Root", "Child A", "Grandchild A1"}


@pytest.mark.asyncio
async def test_tree_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/work-items/{fake_id}/tree")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_work_item_new_fields(db_session, app_client, seed_project):
    """Test that new fields (start_date, estimates, completion) are accepted."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Estimated Task",
            "project_id": pid,
            "start_date": "2026-06-01",
            "original_estimate": 16.0,
            "remaining_estimate": 8.0,
            "completion_percentage": 50.0,
        })
        assert r.status_code == 201
        body = r.json()
        assert body["start_date"] == "2026-06-01"
        assert body["original_estimate"] == 16.0
        assert body["remaining_estimate"] == 8.0
        assert body["completion_percentage"] == 50.0

        # Update new fields
        r = await c.put(f"/api/v1/work-items/{body['id']}", json={
            "remaining_estimate": 4.0,
            "completion_percentage": 75.0,
        })
        assert r.status_code == 200
        assert r.json()["remaining_estimate"] == 4.0
        assert r.json()["completion_percentage"] == 75.0
