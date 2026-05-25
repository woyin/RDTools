"""Tests for Risks MCP tools."""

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

    import mcp_server.tools.risks as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_risks_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.risks import list_risks

    result = await list_risks(project_id=str(seed_project.id))
    data = json.loads(result)
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_list_risks_with_data(db_session, seed_user, seed_project):
    from mcp_server.tools.risks import list_risks
    from app.models.risk_alert import RiskAlert

    risk = RiskAlert(
        project_id=seed_project.id,
        risk_type="schedule",
        severity="high",
        title="进度延期风险",
        description="Sprint进度落后",
        evidence='{"reason": "tasks delayed"}',
        status="active",
    )
    db_session.add(risk)
    await db_session.flush()

    result = await list_risks(project_id=str(seed_project.id), severity="high")
    data = json.loads(result)
    assert data["total"] == 1
    assert "进度延期风险" in result
