"""测试用例（TestCase）MCP 工具。

提供测试用例的增删改查能力。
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

from app.models.test_case import TestCase
from app.testing.schemas import TestCaseCreate, TestCaseResponse, TestCaseUpdate


@mcp.tool()
async def list_test_cases(
    project_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出测试用例。可按项目、状态和优先级筛选。

    Args:
        project_id: 项目 UUID（可选）
        status: 测试用例状态（可选）
        priority: 优先级（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
        "status": status,
        "priority": priority,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, TestCase, TestCaseResponse, filters, page, page_size
        )


@mcp.tool()
async def get_test_case(test_case_id: str) -> str:
    """根据 ID 获取单个测试用例的详细信息。

    Args:
        test_case_id: 测试用例 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, TestCase, uuid.UUID(test_case_id), readonly=True)
        if error:
            return error
        resp = TestCaseResponse.model_validate(item).model_dump()
        return format_item("TestCase", resp)


@mcp.tool()
async def create_test_case(
    title: str,
    project_id: str,
    description: str | None = None,
    priority: str = "medium",
    type: str = "functional",
    preconditions: str | None = None,
    steps: str | None = None,
    expected_result: str | None = None,
) -> str:
    """创建一个新的测试用例。

    Args:
        title: 测试用例标题（必填）
        project_id: 所属项目 UUID（必填）
        description: 详细描述（可选）
        priority: 优先级，默认 medium
        type: 测试类型，默认 functional
        preconditions: 前置条件（可选）
        steps: 测试步骤（可选）
        expected_result: 预期结果（可选）
    """
    data: dict[str, Any] = {
        "title": title,
        "project_id": uuid.UUID(project_id),
        "priority": priority,
        "type": type,
    }
    if description is not None:
        data["description"] = description
    if preconditions is not None:
        data["preconditions"] = preconditions
    if steps is not None:
        data["steps"] = steps
    if expected_result is not None:
        data["expected_result"] = expected_result

    async with get_db_session() as db:
        return await create_and_respond(
            db, TestCase, TestCaseResponse, data, identifier_field="title"
        )


@mcp.tool()
async def update_test_case(
    test_case_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    type: str | None = None,
) -> str:
    """更新测试用例的字段。

    Args:
        test_case_id: 测试用例 UUID（必填）
        title: 新标题（可选）
        description: 新描述（可选）
        status: 新状态（可选）
        priority: 新优先级（可选）
        type: 新测试类型（可选）
    """
    data: dict[str, Any] = {}
    if title is not None:
        data["title"] = title
    if description is not None:
        data["description"] = description
    if status is not None:
        data["status"] = status
    if priority is not None:
        data["priority"] = priority
    if type is not None:
        data["type"] = type

    async with get_db_session() as db:
        return await update_and_respond(
            db, TestCase, TestCaseResponse, uuid.UUID(test_case_id), data
        )


@mcp.tool()
async def delete_test_case(test_case_id: str) -> str:
    """删除指定测试用例。

    Args:
        test_case_id: 测试用例 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, TestCase, uuid.UUID(test_case_id))


# --- A28: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.test_case import TestCase as _TestCase

_register_policy("list_test_cases", _ToolPolicy(
    resource="testing", action="view", collection=True))
_register_policy("get_test_case", _ToolPolicy(
    resource="testing", action="view", project_source="object",
    model=_TestCase, object_id_argument="test_case_id"))
_register_policy("create_test_case", _ToolPolicy(
    resource="testing", action="create", project_source="argument"))
_register_policy("update_test_case", _ToolPolicy(
    resource="testing", action="edit", project_source="object",
    model=_TestCase, object_id_argument="test_case_id"))
_register_policy("delete_test_case", _ToolPolicy(
    resource="testing", action="delete", project_source="object",
    model=_TestCase, object_id_argument="test_case_id"))
