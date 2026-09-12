"""测试执行（TestRun）MCP 工具。

提供测试执行的增删改查能力。
"""

import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    delete_and_respond,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.test_run import TestRun
from app.test_runs.schemas import TestRunCreate, TestRunResponse, TestRunUpdate


@mcp.tool()
async def list_test_runs(
    project_id: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出测试执行。可按项目和状态筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 测试执行状态（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, TestRun, TestRunResponse, filters, page, page_size
        )


@mcp.tool()
async def get_test_run(test_run_id: str) -> str:
    """根据 ID 获取单个测试执行的详细信息。

    Args:
        test_run_id: 测试执行 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, TestRun, uuid.UUID(test_run_id), readonly=True)
        if error:
            return error
        resp = TestRunResponse.model_validate(item).model_dump()
        return format_item("TestRun", resp)


@mcp.tool()
async def create_test_run(
    name: str,
    project_id: str,
    description: str | None = None,
    status: str | None = None,
) -> str:
    """创建一个新的测试执行。

    Args:
        name: 测试执行名称（必填）
        project_id: 所属项目 UUID（必填）
        description: 详细描述（可选）
        status: 状态（可选，默认 planned）
    """
    data: dict[str, Any] = {
        "name": name,
        "project_id": uuid.UUID(project_id),
    }
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status

    async with get_db_session() as db:
        return await create_and_respond(
            db, TestRun, TestRunResponse, data, identifier_field="name"
        )


@mcp.tool()
async def update_test_run(
    test_run_id: str,
    name: str | None = None,
    description: str | None = None,
    status: str | None = None,
    summary: str | None = None,
) -> str:
    """更新测试执行的字段。

    Args:
        test_run_id: 测试执行 UUID（必填）
        name: 新名称（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        summary: 新摘要（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status
    if summary is not None:
        data["summary"] = summary

    async with get_db_session() as db:
        return await update_and_respond(
            db, TestRun, TestRunResponse, uuid.UUID(test_run_id), data
        )


@mcp.tool()
async def delete_test_run(test_run_id: str) -> str:
    """删除指定测试执行。

    Args:
        test_run_id: 测试执行 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, TestRun, uuid.UUID(test_run_id))


# --- A28: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.test_run import TestRun as _TestRun

_register_policy("list_test_runs", _ToolPolicy(
    resource="testing", action="view", collection=True))
_register_policy("get_test_run", _ToolPolicy(
    resource="testing", action="view", project_source="object",
    model=_TestRun, object_id_argument="test_run_id"))
_register_policy("create_test_run", _ToolPolicy(
    resource="testing", action="create", project_source="argument"))
_register_policy("update_test_run", _ToolPolicy(
    resource="testing", action="edit", project_source="object",
    model=_TestRun, object_id_argument="test_run_id"))
_register_policy("delete_test_run", _ToolPolicy(
    resource="testing", action="delete", project_source="object",
    model=_TestRun, object_id_argument="test_run_id"))
