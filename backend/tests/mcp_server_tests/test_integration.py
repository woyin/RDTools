"""End-to-end MCP server integration tests."""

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
