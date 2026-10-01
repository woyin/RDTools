"""Time logs API tests: CRUD, summary."""

import uuid

import httpx
import pytest



async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_time_log_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create a work item
        r = await c.post("/api/v1/work-items/", json={
            "title": "Timed Task", "project_id": pid,
        })
        wi_id = r.json()["id"]

        # Create time log
        r = await c.post("/api/v1/time-logs/", json={
            "work_item_id": wi_id,
            "hours": 3.5,
            "logged_date": "2026-05-20",
            "description": "Coding",
            "activity_type": "development",
        })
        assert r.status_code == 201
        body = r.json()
        assert body["hours"] == 3.5
        assert body["activity_type"] == "development"
        log_id = body["id"]

        # List
        r = await c.get(f"/api/v1/time-logs/?work_item_id={wi_id}")
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Update
        r = await c.put(f"/api/v1/time-logs/{log_id}", json={
            "hours": 5.0,
            "description": "Coding + review",
        })
        assert r.status_code == 200
        assert r.json()["hours"] == 5.0

        r = await c.get(f"/api/v1/time-logs/summary?work_item_id={wi_id}")
        assert r.status_code == 200
        assert r.json()["total_hours"] == 5.0
        assert r.json()["entry_count"] == 1

        # Delete
        r = await c.delete(f"/api/v1/time-logs/{log_id}")
        assert r.status_code == 204

        # Verify deleted
        r = await c.get(f"/api/v1/time-logs/?work_item_id={wi_id}")
        assert r.status_code == 200
        assert all(l["id"] != log_id for l in r.json())
        r = await c.get(f"/api/v1/time-logs/summary?work_item_id={wi_id}")
        assert r.status_code == 200
        assert r.json()["total_hours"] == 0.0
        assert r.json()["entry_count"] == 0


@pytest.mark.asyncio
async def test_time_summary(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/work-items/", json={
            "title": "Summary Task", "project_id": pid,
        })
        wi_id = r.json()["id"]

        # Add multiple logs
        await c.post("/api/v1/time-logs/", json={
            "work_item_id": wi_id,
            "hours": 2.0,
            "logged_date": "2026-05-18",
            "activity_type": "development",
        })
        await c.post("/api/v1/time-logs/", json={
            "work_item_id": wi_id,
            "hours": 1.5,
            "logged_date": "2026-05-19",
            "activity_type": "testing",
        })
        await c.post("/api/v1/time-logs/", json={
            "work_item_id": wi_id,
            "hours": 0.5,
            "logged_date": "2026-05-20",
            "activity_type": "development",
        })

        # Get summary
        r = await c.get(f"/api/v1/time-logs/summary?work_item_id={wi_id}")
        assert r.status_code == 200
        body = r.json()
        assert body["total_hours"] == 4.0
        assert body["entry_count"] == 3
        assert body["by_activity"]["development"] == 2.5
        assert body["by_activity"]["testing"] == 1.5


@pytest.mark.asyncio
async def test_time_log_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.put(f"/api/v1/time-logs/{fake_id}", json={"hours": 1.0})
        assert r.status_code == 404

        r = await c.delete(f"/api/v1/time-logs/{fake_id}")
        assert r.status_code == 404
