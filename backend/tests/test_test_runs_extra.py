"""Extra test-runs router tests: list results and update result endpoints."""

import uuid

import httpx
import pytest


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_run_with_result(c, project_id: str) -> tuple[str, str]:
    r = await c.post(
        "/api/v1/test-runs/",
        json={
            "project_id": project_id,
            "name": f"Run-{uuid.uuid4().hex[:6]}",
            "results": [{"status": "not_run"}],
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    return data["id"], data["results"][0]["id"]


@pytest.mark.asyncio
async def test_list_test_run_results(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        run_id, result_id = await _create_run_with_result(c, str(seed_project.id))
        r = await c.get(f"/api/v1/test-runs/{run_id}/results")
        assert r.status_code == 200, r.text
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]["id"] == result_id
        assert rows[0]["status"] == "not_run"


@pytest.mark.asyncio
async def test_update_test_run_result(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        run_id, result_id = await _create_run_with_result(c, str(seed_project.id))
        r = await c.put(
            f"/api/v1/test-runs/{run_id}/results/{result_id}",
            json={"status": "passed", "actual_result": "all good"},
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["status"] == "passed"
        assert data["actual_result"] == "all good"
        assert data["executed_at"] is not None
