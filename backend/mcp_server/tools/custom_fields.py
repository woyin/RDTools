"""自定义字段（CustomField）MCP 工具。

提供自定义字段的查询、创建和更新能力。
"""

import json
import uuid
from typing import Any

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    create_and_respond,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
    update_and_respond,
)

from app.models.custom_field import CustomField
from app.custom_fields.schemas import CustomFieldCreate, CustomFieldResponse, CustomFieldUpdate


@mcp.tool()
async def list_custom_fields(
    project_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出自定义字段。可按项目筛选。

    Args:
        project_id: 项目 UUID（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    filters: dict[str, Any] = parse_filters({
        "project_id": uuid.UUID(project_id) if project_id else None,
    })
    async with get_db_session() as db:
        return await list_with_filters(
            db, CustomField, CustomFieldResponse, filters, page, page_size
        )


@mcp.tool()
async def get_custom_field(field_id: str) -> str:
    """根据 ID 获取单个自定义字段的详细信息。

    Args:
        field_id: 自定义字段 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, CustomField, uuid.UUID(field_id), readonly=True)
        if error:
            return error
        resp = CustomFieldResponse.model_validate(item).model_dump()
        from mcp_server.tools._helpers import format_item
        return format_item("CustomField", resp)


@mcp.tool()
async def create_custom_field(
    project_id: str,
    name: str,
    field_key: str,
    field_type: str = "text",
    options: dict | None = None,
    required: bool = False,
    default_value: str | None = None,
    description: str | None = None,
    sort_order: int = 0,
) -> str:
    """创建一个新的自定义字段。

    Args:
        project_id: 所属项目 UUID（必填）
        name: 字段名称（必填）
        field_key: 字段唯一键（必填）
        field_type: 字段类型，默认 text
        options: 选项配置（可选）
        required: 是否必填，默认 False
        default_value: 默认值（可选）
        description: 描述（可选）
        sort_order: 排序序号，默认 0
    """
    data: dict[str, Any] = {
        "project_id": uuid.UUID(project_id),
        "name": name,
        "field_key": field_key,
        "field_type": field_type,
        "required": required,
        "sort_order": sort_order,
    }
    if options is not None:
        data["options"] = json.dumps(options, ensure_ascii=False)
    if default_value is not None:
        data["default_value"] = default_value
    if description is not None:
        data["description"] = description

    async with get_db_session() as db:
        return await create_and_respond(
            db, CustomField, CustomFieldResponse, data, identifier_field="field_key"
        )


@mcp.tool()
async def update_custom_field(
    field_id: str,
    name: str | None = None,
    field_type: str | None = None,
    options: dict | None = None,
    required: bool | None = None,
    default_value: str | None = None,
    description: str | None = None,
    sort_order: int | None = None,
) -> str:
    """更新自定义字段的属性。

    Args:
        field_id: 自定义字段 UUID（必填）
        name: 新名称（可选）
        field_type: 新类型（可选）
        options: 新选项配置（可选）
        required: 是否必填（可选）
        default_value: 新默认值（可选）
        description: 新描述（可选）
        sort_order: 新排序序号（可选）
    """
    data: dict[str, Any] = {}
    if name is not None:
        data["name"] = name
    if field_type is not None:
        data["field_type"] = field_type
    if options is not None:
        data["options"] = json.dumps(options, ensure_ascii=False)
    if required is not None:
        data["required"] = required
    if default_value is not None:
        data["default_value"] = default_value
    if description is not None:
        data["description"] = description
    if sort_order is not None:
        data["sort_order"] = sort_order

    async with get_db_session() as db:
        return await update_and_respond(
            db, CustomField, CustomFieldResponse, uuid.UUID(field_id), data
        )


# --- A29: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.custom_field import CustomField as _CustomField

_register_policy("list_custom_fields", _ToolPolicy(
    resource="settings", action="view", collection=True))
_register_policy("get_custom_field", _ToolPolicy(
    resource="settings", action="view", project_source="object",
    model=_CustomField, object_id_argument="field_id"))
_register_policy("create_custom_field", _ToolPolicy(
    resource="settings", action="edit", project_source="argument"))
_register_policy("update_custom_field", _ToolPolicy(
    resource="settings", action="edit", project_source="object",
    model=_CustomField, object_id_argument="field_id"))
