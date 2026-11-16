"""Filters API tests: search, saved filters CRUD."""

import uuid

import httpx
import pytest



async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_search_with_conditions(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create some work items
        await c.post("/api/v1/work-items/", json={
            "title": "Bug A", "project_id": pid, "type": "bug",
        })
        await c.post("/api/v1/work-items/", json={
            "title": "Task B", "project_id": pid, "type": "task",
        })

        # Search for bugs
        r = await c.post("/api/v1/filters/search", json={
            "project_id": pid,
            "conditions": [
                {"field": "type", "operator": "eq", "value": "bug"},
            ],
        })
        assert r.status_code == 200
        body = r.json()
        assert body["total"] >= 1
        assert all(item["type"] == "bug" for item in body["items"])


@pytest.mark.asyncio
async def test_search_contains_operator(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        await c.post("/api/v1/work-items/", json={
            "title": "Important Feature X", "project_id": pid,
        })
        await c.post("/api/v1/work-items/", json={
            "title": "Routine Task", "project_id": pid,
        })

        r = await c.post("/api/v1/filters/search", json={
            "project_id": pid,
            "conditions": [
                {"field": "title", "operator": "contains", "value": "Important"},
            ],
        })
        assert r.status_code == 200
        body = r.json()
        assert body["total"] >= 1
        assert any("Important" in item["title"] for item in body["items"])


@pytest.mark.asyncio
async def test_saved_filter_crud(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        # Create saved filter
        r = await c.post("/api/v1/filters/", json={
            "name": "My Bugs",
            "project_id": pid,
            "is_shared": True,
            "conditions": [
                {"field": "type", "operator": "eq", "value": "bug"},
            ],
        })
        assert r.status_code == 201
        body = r.json()
        assert body["name"] == "My Bugs"
        assert body["is_shared"] is True
        filter_id = body["id"]

        # List filters
        r = await c.get(f"/api/v1/filters/?project_id={pid}")
        assert r.status_code == 200
        assert len(r.json()) >= 1

        # Update filter
        r = await c.put(f"/api/v1/filters/{filter_id}", json={
            "name": "My Bugs V2",
        })
        assert r.status_code == 200
        assert r.json()["name"] == "My Bugs V2"

        # Delete filter
        r = await c.delete(f"/api/v1/filters/{filter_id}")
        assert r.status_code == 204


@pytest.mark.asyncio
async def test_update_saved_filter_with_only_rql_does_not_write_null_conditions(
    db_session, app_client, seed_project
):
    """A partial update that sends only ``rql`` must not null ``conditions``.

    ``conditions`` is NOT NULL; the legacy column used to be overwritten with
    ``None`` and the request answered 500. The saved filter keeps the same
    shape a create with only ``rql`` produces: an empty legacy list.
    """
    async with await _client(app_client) as c:
        created = await c.post("/api/v1/filters/", json={
            "name": "只给 RQL",
            "project_id": str(seed_project.id),
            "conditions": [{"field": "type", "operator": "eq", "value": "bug"}],
        })
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["conditions"] != []

        updated = await c.put(f"/api/v1/filters/{body['id']}", json={
            "rql": "type = 'task'",
        })
        assert updated.status_code == 200, updated.text
        payload = updated.json()
        assert payload["rql"] == "type = 'task'"
        assert payload["conditions"] == []


@pytest.mark.asyncio
async def test_saved_filter_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        fake_id = str(uuid.uuid4())
        r = await c.put(f"/api/v1/filters/{fake_id}", json={"name": "X"})
        assert r.status_code == 404

        r = await c.delete(f"/api/v1/filters/{fake_id}")
        assert r.status_code == 404
