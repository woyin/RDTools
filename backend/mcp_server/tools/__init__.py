"""MCP Tool 注册。

每个子模块定义一组 tool，并在导入时通过 ``@mcp.tool()`` 自动注册到
FastMCP 实例。导入本包会加载所有工具模块。
"""

from mcp_server.tools import (
    ai,
    attachments,
    audit_logs,
    comments,
    custom_fields,
    dashboards,
    filters,
    integrations,
    issues,
    notifications,
    portfolios,
    projects,
    releases,
    reports,
    requirements,
    risks,
    sprints,
    teams,
    test_cases,
    test_runs,
    time_logs,
    webhooks,
    wiki,
    work_items,
)

__all__ = [
    "ai",
    "attachments",
    "audit_logs",
    "comments",
    "custom_fields",
    "dashboards",
    "filters",
    "integrations",
    "issues",
    "notifications",
    "portfolios",
    "projects",
    "releases",
    "reports",
    "requirements",
    "risks",
    "sprints",
    "teams",
    "test_cases",
    "test_runs",
    "time_logs",
    "webhooks",
    "wiki",
    "work_items",
]
