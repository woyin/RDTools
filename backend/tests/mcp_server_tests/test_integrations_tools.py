"""Tests for Integrations MCP tools."""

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

    import mcp_server.tools.integrations as mod
    monkeypatch.setattr(mod, "get_db_session", _fake_session)


@pytest.mark.asyncio
async def test_list_integrations_empty(db_session, seed_user, seed_project):
    from mcp_server.tools.integrations import list_integrations

    result = await list_integrations(project_id=str(seed_project.id))
    assert '"items": []' in result or '"items":[]' in result


@pytest.mark.asyncio
async def test_create_integration(db_session, seed_user, seed_project):
    from mcp_server.tools.integrations import create_integration

    result = await create_integration(
        project_id=str(seed_project.id),
        integration_type="github",
        name="GitHub集成",
        config={"repo": "org/repo"},
    )
    assert "已创建" in result


@pytest.mark.asyncio
async def test_get_integration(db_session, seed_user, seed_project):
    from mcp_server.tools.integrations import create_integration, get_integration

    created = await create_integration(
        project_id=str(seed_project.id),
        integration_type="gitlab",
        name="GitLab集成",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    integration_id = data["id"]

    result = await get_integration(integration_id)
    assert "GitLab集成" in result


@pytest.mark.asyncio
async def test_delete_integration(db_session, seed_user, seed_project):
    from mcp_server.tools.integrations import create_integration, delete_integration

    created = await create_integration(
        project_id=str(seed_project.id),
        integration_type="jenkins",
        name="Jenkins集成",
    )
    lines = created.strip().split("\n")
    data = json.loads(lines[1])
    integration_id = data["id"]

    result = await delete_integration(integration_id=integration_id)
    assert "已删除" in result
