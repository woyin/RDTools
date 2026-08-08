"""Work items API tests: CRUD, import, status transitions."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_work_item_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Task 1", "project_id": pid, "type": "task",
        })
        assert r.status_code == 201
        wfid = r.json()["id"]

        r = await c.get(f"/api/v1/work-items/?project_id={pid}")
        assert r.status_code == 200
        assert any(wi["id"] == wfid for wi in r.json())

        r = await c.get(f"/api/v1/work-items/{wfid}")
        assert r.status_code == 200
        assert r.json()["title"] == "Task 1"

        r = await c.put(f"/api/v1/work-items/{wfid}", json={"title": "Updated"})
        assert r.status_code == 200
        assert r.json()["title"] == "Updated"


@pytest.mark.asyncio
async def test_work_item_status_patch(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Status test", "project_id": pid,
        })
        wfid = r.json()["id"]

        r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={
            "status": "needs_review",
        })
        assert r.status_code == 200
        assert r.json()["status"] == "needs_review"


@pytest.mark.asyncio
async def test_work_item_status_rejects_stale_revision(db_session, app_client, seed_project):
    """A stale status change must not overwrite a newer workflow decision."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/work-items/", json={
            "title": "Concurrent status test", "project_id": pid,
        })
        work_item = created.json()

        advanced = await c.patch(
            f"/api/v1/work-items/{work_item['id']}/status",
            json={"status": "needs_review", "expected_revision": work_item["revision"]},
        )
        assert advanced.status_code == 200
        assert advanced.json()["revision"] == work_item["revision"] + 1

        stale = await c.patch(
            f"/api/v1/work-items/{work_item['id']}/status",
            json={"status": "ready_for_planning", "expected_revision": work_item["revision"]},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"] == "事项已被其他人更新，请刷新后重试"


@pytest.mark.asyncio
async def test_work_item_full_lifecycle(db_session, app_client, seed_project):
    """Test valid status transitions through the full lifecycle."""
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Lifecycle", "project_id": pid,
        })
        wfid = r.json()["id"]

        for status in ["ready_for_planning", "in_progress", "needs_validation", "done"]:
            r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={"status": status})
            assert r.status_code == 200, f"Failed at transition to {status}"
            assert r.json()["status"] == status


@pytest.mark.asyncio
async def test_work_item_invalid_status_transition(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Bad transition", "project_id": pid,
        })
        wfid = r.json()["id"]
        # Set to done via valid path
        for status in ["ready_for_planning", "in_progress", "needs_validation", "done"]:
            await c.patch(f"/api/v1/work-items/{wfid}/status", json={"status": status})

        # Now try invalid: done -> in_progress
        r = await c.patch(f"/api/v1/work-items/{wfid}/status", json={
            "status": "in_progress",
        })
        assert r.status_code == 422


@pytest.mark.asyncio
async def test_work_item_import(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/import", json={
            "items": [
                {"raw_text": "Item 1"},
                {"raw_text": "Item 2"},
                {"raw_text": ""},
            ],
            "source_type": "pasted_text",
            "project_id": pid,
        })
        assert r.status_code == 200
        body = r.json()
        assert len(body["created"]) == 2
        assert len(body["failed"]) == 1


@pytest.mark.asyncio
async def test_work_item_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.get(f"/api/v1/work-items/{fake_id}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_work_item_filtering(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Filter test", "project_id": pid, "type": "bug",
        })
        assert r.status_code == 201

        r = await c.get(f"/api/v1/work-items/?project_id={pid}&type=bug")
        assert r.status_code == 200
        assert all(wi["type"] == "bug" for wi in r.json())
