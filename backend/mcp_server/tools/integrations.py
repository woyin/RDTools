"""第三方集成（Integration）MCP 工具。

提供集成的查询、创建和删除能力。
"""

import json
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
)

from app.models.integration import Integration
from app.integrations.schemas import IntegrationCreate, IntegrationResponse


@mcp.tool()
async def list_integrations(
    project_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出第三方集成。可按项目筛选。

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
            db, Integration, IntegrationResponse, filters, page, page_size
        )


@mcp.tool()
async def get_integration(integration_id: str) -> str:
    """根据 ID 获取单个集成的详细信息。

    Args:
        integration_id: 集成 UUID
    """
    async with get_db_session() as db:
        item, error = await get_entity_or_error(db, Integration, uuid.UUID(integration_id), readonly=True)
        if error:
            return error
        resp = IntegrationResponse.model_validate(item).model_dump()
        return format_item("Integration", resp)


@mcp.tool()
async def create_integration(
    project_id: str,
    integration_type: str,
    name: str,
    config: dict | None = None,
) -> str:
    """创建一个新的第三方集成。

    Args:
        project_id: 所属项目 UUID（必填）
        integration_type: 集成类型（必填，如 github/gitlab/jenkins 等）
        name: 集成名称（必填）
        config: 集成配置（可选）
    """
    import secrets

    data: dict[str, Any] = {
        "project_id": uuid.UUID(project_id),
        "integration_type": integration_type,
        "name": name,
        "webhook_token": secrets.token_hex(32),
    }
    if config is not None:
        data["config"] = json.dumps(config, ensure_ascii=False)

    async with get_db_session() as db:
        return await create_and_respond(
            db, Integration, IntegrationResponse, data, identifier_field="name"
        )


@mcp.tool()
async def delete_integration(integration_id: str) -> str:
    """删除指定的第三方集成。

    Args:
        integration_id: 集成 UUID
    """
    async with get_db_session() as db:
        return await delete_and_respond(db, Integration, uuid.UUID(integration_id))
