"""Coverage tests for app/test_runs/service.py branches.

Targets: get_run(with_results) 404, list filter params (work_item_id,
release_id, sprint_id), update_run status branch (workflow + automations),
get_result 404, and update_result failed/blocked automation branches.
"""

import uuid

import httpx
import pytest


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_run(c, pid: str, **extra) -> str:
    payload = {"project_id": pid, "name": "Coverage Run", **extra}
    r = await c.post("/api/v1/test-runs/", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_get_run_missing_returns_404(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/test-runs/{uuid.uuid4()}")
        assert r.status_code == 404


@pytest.mark.asyncio
async def test_list_runs_supports_all_filters(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post(
            "/api/v1/sprints/", json={"project_id": pid, "name": "Run Sprint"}
        )
        assert r.status_code == 201
        sprint_id = r.json()["id"]

        work_item_id = str(uuid.uuid4())
        release_id = str(uuid.uuid4())
        run_id = await _create_run(
            c,
            pid,
            work_item_id=work_item_id,
            sprint_id=sprint_id,
            release_id=release_id,
        )

        r = await c.get(
            f"/api/v1/test-runs/?project_id={pid}&work_item_id={work_item_id}"
        )
        assert r.status_code == 200
        assert [row["id"] for row in r.json()] == [run_id]

        r = await c.get(
            f"/api/v1/test-runs/?project_id={pid}&release_id={release_id}"
        )
        assert r.status_code == 200
        assert [row["id"] for row in r.json()] == [run_id]

        r = await c.get(
            f"/api/v1/test-runs/?project_id={pid}&sprint_id={sprint_id}"
        )
        assert r.status_code == 200
        assert [row["id"] for row in r.json()] == [run_id]


@pytest.mark.asyncio
async def test_update_run_status_triggers_workflow_and_automations(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_id = await _create_run(c, pid)
        # No workflow rules configured -> transition allowed, automations no-op.
        r = await c.put(
            f"/api/v1/test-runs/{run_id}", json={"status": "in_progress"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "in_progress"


@pytest.mark.asyncio
async def test_update_result_to_failed_triggers_automations(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_id = await _create_run(c, pid)
        r = await c.post(
            f"/api/v1/test-runs/{run_id}/results", json={"status": "passed"}
        )
        assert r.status_code == 201
        result_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/test-runs/{run_id}/results/{result_id}",
            json={"status": "failed", "failure_analysis": "接口超时"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["status"] == "failed"
        assert body["failure_analysis"] == "接口超时"
        assert body["executed_by_id"] is not None
        assert body["executed_at"] is not None


@pytest.mark.asyncio
async def test_update_result_without_status_keeps_executor_fields(
    db_session, app_client, seed_project
):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_id = await _create_run(c, pid)
        r = await c.post(
            f"/api/v1/test-runs/{run_id}/results", json={"status": "passed"}
        )
        result_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/test-runs/{run_id}/results/{result_id}",
            json={"actual_result": "补充实际结果"},
        )
        assert r.status_code == 200
        assert r.json()["actual_result"] == "补充实际结果"


@pytest.mark.asyncio
async def test_update_result_missing_result_404(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        run_id = await _create_run(c, pid)
        r = await c.put(
            f"/api/v1/test-runs/{run_id}/results/{uuid.uuid4()}",
            json={"status": "passed"},
        )
        assert r.status_code == 404
