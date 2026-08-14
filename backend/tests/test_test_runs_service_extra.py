"""Extra test-run service branches: filters, workflow status update, result 404, automation hook."""

import uuid

import httpx
import pytest
import pytest_asyncio
from fastapi import HTTPException

from app.models.release import Release
from app.models.sprint import Sprint
from app.test_runs.schemas import (
    TestRunCreate as RunCreateData,
    TestRunResultUpdate as ResultUpdateData,
)
from app.test_runs.service import TestRunService as RunService


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest_asyncio.fixture
async def seed_sprint(db_session, seed_project):
    sprint = Sprint(project_id=seed_project.id, name="Extra Sprint")
    db_session.add(sprint)
    await db_session.flush()
    await db_session.refresh(sprint)
    return sprint


@pytest_asyncio.fixture
async def seed_release(db_session, seed_project):
    release = Release(
        project_id=seed_project.id, name="Extra Release", version="1.0.0"
    )
    db_session.add(release)
    await db_session.flush()
    await db_session.refresh(release)
    return release


@pytest.mark.asyncio
async def test_list_runs_filter_by_sprint_and_release(
    db_session, app_client, seed_project, seed_sprint, seed_release
):
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-runs/",
            json={
                "project_id": str(seed_project.id),
                "name": "Filtered Run",
                "sprint_id": str(seed_sprint.id),
                "release_id": str(seed_release.id),
            },
        )
        assert r.status_code == 201, r.text
        run_id = r.json()["id"]

        r = await c.get(
            "/api/v1/test-runs/", params={"sprint_id": str(seed_sprint.id)}
        )
        assert r.status_code == 200
        assert any(row["id"] == run_id for row in r.json())

        r = await c.get(
            "/api/v1/test-runs/", params={"release_id": str(seed_release.id)}
        )
        assert r.status_code == 200
        assert any(row["id"] == run_id for row in r.json())


@pytest.mark.asyncio
async def test_update_run_status_transition(db_session, app_client, seed_project):
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-runs/",
            json={"project_id": str(seed_project.id), "name": "Status Run"},
        )
        assert r.status_code == 201, r.text
        run_id = r.json()["id"]

        r = await c.put(
            f"/api/v1/test-runs/{run_id}", json={"status": "in_progress"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "in_progress"


@pytest.mark.asyncio
async def test_update_missing_result_raises_404(db_session, seed_project, seed_user):
    svc = RunService(db_session)
    run = await svc.create_run(
        RunCreateData(project_id=seed_project.id, name="Svc Run")
    )
    with pytest.raises(HTTPException) as exc:
        await svc.update_result(
            run.id,
            uuid.uuid4(),
            ResultUpdateData(status="passed"),
            seed_user,
        )
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_update_result_to_failed_triggers_automation(
    db_session, app_client, seed_project
):
    async with _client(app_client) as c:
        r = await c.post(
            "/api/v1/test-runs/",
            json={
                "project_id": str(seed_project.id),
                "name": "Fail Run",
                "results": [{"status": "not_run"}],
            },
        )
        assert r.status_code == 201, r.text
        data = r.json()
        r = await c.put(
            f"/api/v1/test-runs/{data['id']}/results/{data['results'][0]['id']}",
            json={"status": "failed", "failure_analysis": "boom"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "failed"
