"""Reports export API tests: PDF and Excel generation."""

import httpx
import pytest

from app.main import app


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_export_pdf(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/pdf", json={
            "report_type": "burndown",
            "title": "Sprint Burndown",
            "project_id": pid,
        })
        assert r.status_code == 200
        # Content should be either PDF or HTML fallback
        assert len(r.content) > 0
        assert "content-disposition" in r.headers
        assert "report" in r.headers["content-disposition"]


@pytest.mark.asyncio
async def test_export_excel(db_session, app_client, seed_project):
    pid = str(seed_project.id)
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/excel", json={
            "report_type": "defect_metrics",
            "title": "Defect Report",
            "project_id": pid,
        })
        assert r.status_code == 200
        # Content should be either xlsx or CSV fallback
        assert len(r.content) > 0
        assert "content-disposition" in r.headers
        assert "report" in r.headers["content-disposition"]


@pytest.mark.asyncio
async def test_export_pdf_with_filters(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/pdf", json={
            "report_type": "velocity",
            "title": "Velocity Report",
            "filters": {"limit": 5},
        })
        assert r.status_code == 200
        assert len(r.content) > 0


@pytest.mark.asyncio
async def test_export_excel_minimal(db_session, app_client):
    async with await _client(app_client) as c:
        r = await c.post("/api/v1/reports/export/excel", json={
            "report_type": "burnup",
            "title": "Burnup",
        })
        assert r.status_code == 200
        # Should be CSV since openpyxl is not installed
        content_type = r.headers.get("content-type", "")
        assert "text/csv" in content_type or "spreadsheetml" in content_type
