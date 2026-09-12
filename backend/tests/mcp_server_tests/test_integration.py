"""End-to-end MCP server integration tests."""

import uuid

import pytest
from starlette.testclient import TestClient


@pytest.mark.asyncio
async def test_mcp_server_lists_tools():
    import mcp_server.tools  # noqa: F401
    from mcp_server.server import mcp

    tools = await mcp.list_tools()
    tool_names = {tool.name for tool in tools}

    expected_names = {
        "list_work_items",
        "create_work_item",
        "get_work_item",
        "update_work_item",
        "delete_work_item",
        "transition_work_item",
        "list_requirements",
        "create_requirement",
        "list_issues",
        "create_issue",
        "list_projects",
        "create_project",
        "list_teams",
        "create_team",
        "list_sprints",
        "create_sprint",
        "list_releases",
        "create_release",
        "list_test_cases",
        "create_test_case",
        "list_test_runs",
        "create_test_run",
        "list_custom_fields",
        "create_custom_field",
        "list_saved_filters",
        "create_saved_filter",
        "ai_analyze_requirement",
        "list_dashboards",
        "export_sprint_report",
        "list_integrations",
        "list_comments",
        "upload_attachment",
        "list_wiki_pages",
        "list_time_logs",
        "list_notifications",
        "list_audit_logs",
        "list_risks",
    }

    assert expected_names.issubset(tool_names)
    assert len(tools) >= 60


def test_tool_call_without_auth_returns_error():
    from mcp_server.config import get_mcp_settings
    from mcp_server.transports import app

    response = TestClient(app).post("/mcp")

    if get_mcp_settings().mcp.auth.require_auth:
        assert response.status_code == 401
        assert response.json() == {"error": "Unauthorized"}
    else:
        assert response.status_code == 200


# --- A19: dispatch guard enforcement ------------------------------------------


@pytest.mark.asyncio
async def test_guard_denies_before_business_side_effects(db_session, seed_user, seed_project, monkeypatch):
    """被拒绝的调用不执行工具体：越权创建不落任何行。"""
    from contextlib import asynccontextmanager
    from sqlalchemy import select

    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem
    from mcp_server.session import set_current_user
    from mcp_server.server import mcp
    from mcp_server.tools import work_items as wi_mod

    stranger = User(
        username=f"guard-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    foreign_project = Project(
        name=f"G-{uuid.uuid4().hex[:6]}",
        key=f"GU{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()

    @asynccontextmanager
    async def fake_session():
        yield db_session

    monkeypatch.setattr(wi_mod, "get_db_session", fake_session)
    import mcp_server.session as session_mod
    monkeypatch.setattr(session_mod, "get_db_session", fake_session)

    set_current_user(seed_user)  # not a member of foreign_project
    result = await mcp.call_tool(
        "create_work_item",
        {"title": "should not exist", "project_id": str(foreign_project.id)},
    )
    text = result[0].text
    assert "错误" in text

    rows = (
        await db_session.execute(
            select(WorkItem).where(WorkItem.title == "should not exist")
        )
    ).scalars().all()
    assert rows == []


@pytest.mark.asyncio
async def test_same_connection_identity_isolation(db_session, seed_user, seed_project, monkeypatch):
    """同连接上先后两个身份，各自只看到自己的可见集合。"""
    from contextlib import asynccontextmanager

    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem
    from mcp_server.session import set_current_user
    from mcp_server.server import mcp
    from mcp_server.tools import work_items as wi_mod

    stranger = User(
        username=f"iso-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    foreign_project = Project(
        name=f"I-{uuid.uuid4().hex[:6]}",
        key=f"IS{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(foreign_project)
    await db_session.flush()
    foreign_item = WorkItem(
        title="stranger item", project_id=foreign_project.id, reporter_id=stranger.id
    )
    db_session.add(foreign_item)
    await db_session.flush()

    @asynccontextmanager
    async def fake_session():
        yield db_session

    monkeypatch.setattr(wi_mod, "get_db_session", fake_session)
    import mcp_server.session as session_mod
    monkeypatch.setattr(session_mod, "get_db_session", fake_session)

    def _text(result) -> str:
        # FastMCP may return content blocks directly or nested sequences.
        while isinstance(result, (list, tuple)) and result and not hasattr(result[0], "text") and not isinstance(result[0], str):
            result = result[0]
        if isinstance(result, (list, tuple)):
            return "".join(
                item.text if hasattr(item, "text") else str(item) for item in result
            )
        return str(result)

    # Request 1: the stranger sees their own item.
    set_current_user(stranger)
    result_a = await mcp.call_tool("list_work_items", {})
    text_a = _text(result_a)

    # Request 2 (same "connection", new request identity): the outsider
    # must not see the stranger's item.
    set_current_user(seed_user)
    result_b = await mcp.call_tool("list_work_items", {})
    text_b = _text(result_b)

    assert "stranger item" in text_a
    assert "stranger item" not in text_b
