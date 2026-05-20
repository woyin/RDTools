"""Custom fields API tests: CRUD, values."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_create_custom_field(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/custom-fields/", json={
            "project_id": pid,
            "name": "Priority Level",
            "field_key": "priority_level",
            "field_type": "select",
            "options": {"choices": ["P0", "P1", "P2"]},
            "required": True,
        })
        assert r.status_code == 201
        body = r.json()
        assert body["name"] == "Priority Level"
        assert body["field_key"] == "priority_level"
        assert body["field_type"] == "select"
        assert body["required"] is True
        cf_id = body["id"]

        # List
        r = await c.get(f"/api/v1/custom-fields/?project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Update
        r = await c.put(f"/api/v1/custom-fields/{cf_id}", json={
            "name": "Priority Level V2",
        })
        assert r.status_code == 200
        assert r.json()["name"] == "Priority Level V2"

        # Delete
        r = await c.delete(f"/api/v1/custom-fields/{cf_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_duplicate_field_key_rejected(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        payload = {
            "project_id": pid,
            "name": "Field A",
            "field_key": "dup_key",
            "field_type": "text",
        }
        r = await c.post("/api/v1/custom-fields/", json=payload)
        assert r.status_code == 201

        r = await c.post("/api/v1/custom-fields/", json=payload)
        assert r.status_code == 409


@pytest.mark.asyncio
async def test_custom_field_values(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create a work item
        r = await c.post("/api/v1/work-items/", json={
            "title": "WI with custom fields", "project_id": pid,
        })
        assert r.status_code == 201
        wi_id = r.json()["id"]

        # Create a custom field
        r = await c.post("/api/v1/custom-fields/", json={
            "project_id": pid,
            "name": "Story Points",
            "field_key": "story_points",
            "field_type": "number",
        })
        assert r.status_code == 201
        cf_id = r.json()["id"]

        # Set value
        r = await c.post(f"/api/v1/custom-fields/work-items/{wi_id}/values", json=[
            {"field_id": cf_id, "value_number": 5.0},
        ])
        assert r.status_code == 201
        body = r.json()
        assert len(body) == 1
        assert body[0]["value_number"] == 5.0

        # Get values
        r = await c.get(f"/api/v1/custom-fields/work-items/{wi_id}/values")
        assert r.status_code == 200
        assert len(r.json()) == 1

        # Update value (upsert)
        r = await c.post(f"/api/v1/custom-fields/work-items/{wi_id}/values", json=[
            {"field_id": cf_id, "value_number": 8.0},
        ])
        assert r.status_code == 201
        assert r.json()[0]["value_number"] == 8.0


@pytest.mark.asyncio
async def test_custom_field_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.put(f"/api/v1/custom-fields/{fake_id}", json={"name": "X"})
        assert r.status_code == 404

        r = await c.delete(f"/api/v1/custom-fields/{fake_id}")
        assert r.status_code == 404
