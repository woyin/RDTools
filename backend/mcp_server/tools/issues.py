"""问题（Issue）MCP 工具。

提供问题的增删改查能力，支持按项目、状态、优先级和严重程度筛选。
"""

import json
import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.issue import Issue
from app.issues.schemas import IssueCreate, IssueResponse, IssueUpdate


@mcp.tool()
async def list_issues(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出问题。可按项目、状态、优先级和严重程度筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 问题状态（可选）
        priority: 优先级（可选）
        severity: 严重程度（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
        "priority": priority,
        "severity": severity,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, Issue, IssueResponse, filters, page, page_size
        )


@mcp.tool()
async def get_issue(issue_id: str) -> str:
    """根据 ID 获取单个问题的详细信息。

    Args:
        issue_id: 问题 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Issue, uuid.UUID(issue_id), readonly=True)
        if error:
            return error
        resp = IssueResponse.model_validate(item).model_dump()
        return format_item("Issue", resp)


@mcp.tool()
async def create_issue(
    summary: str,
    project_id: str,
    issue_type: str = "task",
    priority: str = "medium",
    severity: str | None = None,
    description: str | None = None,
    assignee_id: str | None = None,
) -> str:
    """创建一个新的问题。

    Args:
        summary: 问题摘要（必填）
        project_id: 所属项目 UUID（必填）
        issue_type: 问题类型，默认 task
        priority: 优先级，默认 medium
        severity: 严重程度（可选）
        description: 详细描述（可选）
        assignee_id: 指派人员 UUID（可选）
    """
    data: dict[str, Any] = {
        "summary": summary,
        "project_id": uuid.UUID(project_id),
        "issue_type": issue_type,
        "priority": priority,
    }
    if severity is not None:
        data["severity"] = severity
    if description is not None:
        data["description"] = description
    if assignee_id is not None:
        data["assignee_id"] = uuid.UUID(assignee_id)

    user = get_current_user()
    if user:
        data["reporter_id"] = user.id

    # Issue 模型要求 issue_key 唯一，这里生成一个简短的唯一键
    data["issue_key"] = f"ISS-{uuid.uuid4().hex[:8].upper()}"

    async with get_db_session() as db:
        return await create_and_respond(
            db, Issue, IssueResponse, data, identifier_field="issue_key"
        )


@mcp.tool()
async def update_issue(
    issue_id: str,
    summary: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    severity: str | None = None,
) -> str:
    """更新问题的字段。

    Args:
        issue_id: 问题 UUID（必填）
        summary: 新摘要（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        priority: 新优先级（可选）
        severity: 新严重程度（可选）
    """
    data: dict[str, Any] = {}
    if summary is not None:
        data["summary"] = summary
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status
    if priority is not None:
        data["priority"] = priority
    if severity is not None:
        data["severity"] = severity

    async with get_db_session() as db:
        return await update_and_respond(
            db, Issue, IssueResponse, uuid.UUID(issue_id), data
        )


@mcp.tool()
async def delete_issue(issue_id: str) -> str:
    """删除指定问题。

    Args:
        issue_id: 问题 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Issue, uuid.UUID(issue_id))


# --- A31: authorization registrations (A31 closure: no unregistered tools) ----

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.issue import Issue as _Issue

_register_policy("list_issues", _ToolPolicy(
    resource="issues", action="view", collection=True))
_register_policy("get_issue", _ToolPolicy(
    resource="issues", action="view", project_source="object",
    model=_Issue, object_id_argument="issue_id"))
_register_policy("create_issue", _ToolPolicy(
    resource="issues", action="create", project_source="argument"))
_register_policy("update_issue", _ToolPolicy(
    resource="issues", action="edit", project_source="object",
    model=_Issue, object_id_argument="issue_id"))
_register_policy("delete_issue", _ToolPolicy(
    resource="issues", action="delete", project_source="object",
    model=_Issue, object_id_argument="issue_id"))
