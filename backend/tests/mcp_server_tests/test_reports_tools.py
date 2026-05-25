"""Tests for Reports MCP tools."""

import json
from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def _patch_db_session(db_session, monkeypatch):
    @asynccontextmanager
    async def _fake_session() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    import mcp_server.tools.reports as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_export_sprint_report_no_data(db_session, seed_user, seed_project):
    from mcp_server.tools.reports import export_sprint_report
    import uuid

    result = await export_sprint_report(sprint_id=str(uuid.uuid4()))
    assert "未找到" in result or "错误" in result


@pytest.mark.asyncio
async def test_export_defect_report_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.reports import export_defect_report

    result = await export_defect_report(project_id=str(seed_project.id))
    data = json.loads(result)
    assert data["total_defects"] == 0
    assert data["project_id"] == str(seed_project.id)
