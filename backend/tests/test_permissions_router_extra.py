"""Extra coverage tests for app/permissions/router.py.

Targets: _ensure_defaults skipping already-seeded rows, POST upsert
(create + update branches), PUT update by id.
"""

import httpx
import pytest


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_matrix_second_call_skips_existing_defaults(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r1 = await c.get(f"/api/v1/permissions/matrix?project_id={pid}")
        assert r1.status_code == 200
        first_count = len(r1.json()["permissions"])
        assert first_count > 0

        # Second call: every default row already exists -> skipped.
        r2 = await c.get(f"/api/v1/permissions/matrix?project_id={pid}")
        assert r2.status_code == 200
        assert len(r2.json()["permissions"]) == first_count


@pytest.mark.asyncio
async def test_upsert_permission_creates_then_updates(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        payload = {
            "project_id": pid,
            "role": "member",
            "resource": "requirements",
            "action": "delete",
            "allowed": False,
        }
        r = await c.post("/api/v1/permissions/", json=payload)
        assert r.status_code == 200, r.text
        created = r.json()
        assert created["allowed"] is False

        # Same (role, resource, action) -> updates the existing row.
        payload["allowed"] = True
        r = await c.post("/api/v1/permissions/", json=payload)
        assert r.status_code == 200, r.text
        updated = r.json()
        assert updated["id"] == created["id"]
        assert updated["allowed"] is True


@pytest.mark.asyncio
async def test_update_permission_by_id(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/permissions/",
            json={
                "project_id": pid,
                "role": "viewer",
                "resource": "issues",
                "action": "create",
                "allowed": False,
            },
        )
        assert r.status_code == 200, r.text
        perm_id = r.json()["id"]

        r = await c.put(f"/api/v1/permissions/{perm_id}", json={"allowed": True})
        assert r.status_code == 200, r.text
        assert r.json()["allowed"] is True

        # Matrix reflects the explicit override.
        r = await c.get(f"/api/v1/permissions/matrix?project_id={pid}")
        assert r.status_code == 200
        rows = [
            p
            for p in r.json()["permissions"]
            if p["role"] == "viewer"
            and p["resource"] == "issues"
            and p["action"] == "create"
        ]
        assert rows and rows[0]["allowed"] is True
