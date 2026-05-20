"""Insights and traceability API tests."""

import uuid

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_delivery_insights_returns_counts(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.get(f"/api/v1/insights/delivery?project_id={pid}")
        assert r.status_code == 200
        body = r.json()
        assert "backlog_count" in body
        assert "in_progress_count" in body
        assert "done_count" in body
        assert "validation_pending_count" in body
        assert "validation_failure_count" in body
        assert "release_risk_count" in body


@pytest.mark.asyncio
async def test_traceability_requirement_matrix(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.get(f"/api/v1/traceability/projects/{pid}/requirements")
        assert r.status_code == 200
        body = r.json()
        assert body["project_id"] == pid
        assert "requirements" in body


@pytest.mark.asyncio
async def test_analytics_project_overview(db_session, app_client, seed_project):
    async with await _client(app_client) as c:
        pid = str(seed_project.id)
        r = await c.get(f"/api/v1/analytics/projects/{pid}/overview")
        assert r.status_code == 200
        body = r.json()
        assert body["project"]["id"] == pid
        assert "requirements" in body
        assert "issues" in body
        assert "testing" in body
