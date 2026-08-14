"""Extra processes router tests: 404 branches and stage delete endpoint."""

import uuid

import httpx
import pytest


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_process(c, project_id: str, name: str = "Proc") -> dict:
    r = await c.post(
        "/api/v1/processes/", json={"project_id": project_id, "name": name}
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.mark.asyncio
async def test_update_process_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.put(f"/api/v1/processes/{uuid.uuid4()}", json={"name": "x"})
        assert r.status_code == 404
        assert r.json()["detail"] == "研发流程不存在"


@pytest.mark.asyncio
async def test_delete_process_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.delete(f"/api/v1/processes/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "研发流程不存在"


@pytest.mark.asyncio
async def test_create_stage_missing_process_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.post(
            f"/api/v1/processes/{uuid.uuid4()}/stages", json={"name": "S"}
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "研发流程不存在"


@pytest.mark.asyncio
async def test_update_stage_missing_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        proc = await _create_process(c, str(seed_project.id))
        r = await c.put(
            f"/api/v1/processes/{proc['id']}/stages/{uuid.uuid4()}",
            json={"name": "S"},
        )
        assert r.status_code == 404
        assert r.json()["detail"] == "流程阶段不存在"


@pytest.mark.asyncio
async def test_delete_stage_ok_and_404(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        proc = await _create_process(c, str(seed_project.id))
        r = await c.post(
            f"/api/v1/processes/{proc['id']}/stages",
            json={"name": "Removable Stage", "sort_order": 1},
        )
        assert r.status_code == 201, r.text
        stage_id = r.json()["id"]

        r = await c.delete(f"/api/v1/processes/{proc['id']}/stages/{stage_id}")
        assert r.status_code == 204

        r = await c.delete(f"/api/v1/processes/{proc['id']}/stages/{uuid.uuid4()}")
        assert r.status_code == 404
        assert r.json()["detail"] == "流程阶段不存在"
