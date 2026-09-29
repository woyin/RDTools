"""Tests for Reports MCP tools."""

import json
import uuid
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

    result = await export_sprint_report(sprint_id=str(uuid.uuid4()))
    assert "未找到" in result or "错误" in result


@pytest.mark.asyncio
async def test_export_defect_report_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.reports import export_defect_report

    result = await export_defect_report(project_id=str(seed_project.id))
    data = json.loads(result)
    assert data["total_defects"] == 0
    assert data["project_id"] == str(seed_project.id)


@pytest.mark.asyncio
async def test_export_sprint_report_with_data(db_session, seed_user, seed_project):
    """export_sprint_report 在有快照数据时应返回数据点。"""
    from mcp_server.tools.reports import export_sprint_report
    from app.models.sprint import Sprint
    from app.models.sprint_snapshot import SprintSnapshot
    from datetime import date

    # 直接创建 Sprint 和 Snapshot，避免 create_sprint 的 selectin 级联
    sprint = Sprint(
        project_id=seed_project.id,
        name="Report Sprint",
    )
    db_session.add(sprint)
    await db_session.flush()

    snap = SprintSnapshot(
        sprint_id=sprint.id,
        snapshot_date=date(2026, 5, 1),
        total_items=10,
        completed_items=3,
        total_points=30,
        completed_points=9,
        remaining_hours=40,
    )
    db_session.add(snap)
    await db_session.flush()

    result = await export_sprint_report(sprint_id=str(sprint.id), report_type="burndown")
    data = json.loads(result)
    assert data["total_snapshots"] == 1
    assert data["report_type"] == "burndown"
    assert data["data_points"][0]["total_items"] == 10


@pytest.mark.asyncio
async def test_export_defect_report_with_date_filters(db_session, seed_user, seed_project):
    """export_defect_report 带日期范围应正确筛选。"""
    from mcp_server.tools.reports import export_defect_report
    from app.models.work_item import WorkItem

    # JR-M06: defects are bug-type work items.
    bug = WorkItem(
        project_id=seed_project.id,
        type="bug",
        title="日期筛选测试问题",
        status="needs_triage",
        reporter_id=seed_user.id,
    )
    db_session.add(bug)
    await db_session.flush()

    result = await export_defect_report(
        project_id=str(seed_project.id),
        date_from="2020-01-01",
        date_to="2030-12-31",
    )
    data = json.loads(result)
    assert data["total_defects"] >= 1
    assert data["date_from"] == "2020-01-01"
    assert data["date_to"] == "2030-12-31"
