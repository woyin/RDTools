"""Extra sprint-reports router tests: ValueError branches mapped to HTTP 404."""

import uuid

import httpx
import pytest

from app.sprint_reports.service import SprintReportService


def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


async def _create_sprint(c, project_id: str, name: str) -> str:
    r = await c.post(
        "/api/v1/sprints/", json={"project_id": project_id, "name": name}
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.asyncio
async def test_burndown_service_value_error_returns_404(
    db_session, app_client, seed_project, monkeypatch
):
    async def raise_value_error(self, sprint_id):
        raise ValueError("迭代不存在")

    monkeypatch.setattr(SprintReportService, "get_burndown", raise_value_error)
    async with _client(app_client) as c:
        sprint_id = await _create_sprint(c, str(seed_project.id), "S-bdn")
        r = await c.get(f"/api/v1/sprints/{sprint_id}/burndown")
        assert r.status_code == 404
        assert r.json()["detail"] == "迭代不存在"


@pytest.mark.asyncio
async def test_burnup_service_value_error_returns_404(
    db_session, app_client, seed_project, monkeypatch
):
    async def raise_value_error(self, sprint_id):
        raise ValueError("迭代不存在")

    monkeypatch.setattr(SprintReportService, "get_burnup", raise_value_error)
    async with _client(app_client) as c:
        sprint_id = await _create_sprint(c, str(seed_project.id), "S-bup")
        r = await c.get(f"/api/v1/sprints/{sprint_id}/burnup")
        assert r.status_code == 404
        assert r.json()["detail"] == "迭代不存在"


@pytest.mark.asyncio
async def test_cumulative_flow_service_value_error_returns_404(
    db_session, app_client, seed_project, monkeypatch
):
    async def raise_value_error(self, sprint_id):
        raise ValueError("迭代不存在")

    monkeypatch.setattr(SprintReportService, "get_cumulative_flow", raise_value_error)
    async with _client(app_client) as c:
        sprint_id = await _create_sprint(c, str(seed_project.id), "S-cf")
        r = await c.get(f"/api/v1/sprints/{sprint_id}/cumulative-flow")
        assert r.status_code == 404
        assert r.json()["detail"] == "迭代不存在"
