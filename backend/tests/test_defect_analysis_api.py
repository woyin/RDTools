"""Defect analysis API tests: metrics, trend, distribution."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_defect_metrics(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-metrics")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "total_defects" in data
        assert "open_defects" in data
        assert "resolved_defects" in data
        assert "avg_resolution_days" in data


@pytest.mark.asyncio
async def test_defect_trend(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-trend?days=7")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "trend" in data
        assert len(data["trend"]) == 8  # 0..7 inclusive = 8 days


@pytest.mark.asyncio
async def test_defect_distribution(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/defect-analysis/projects/{pid}/defect-distribution")
        assert r.status_code == 200
        data = r.json()
        assert data["project_id"] == pid
        assert "by_severity" in data
        assert "by_status" in data
        assert "by_assignee" in data
