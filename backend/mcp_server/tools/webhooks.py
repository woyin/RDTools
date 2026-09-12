"""出站 Webhook（OutboundWebhook）MCP 工具。

提供出站 Webhook 的查询和触发能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import select

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    format_error,
    format_item,
    get_entity_or_error,
    list_with_filters,
    parse_filters,
)

from app.models.outbound_webhook import OutboundWebhook, WebhookDeliveryLog
from app.outbound_webhooks.schemas import (
    OutboundWebhookResponse,
    WebhookDeliveryLogResponse,
)


@mcp.tool()
async def list_webhooks(
    project_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出出站 Webhook。可按项目筛选。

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
            db, OutboundWebhook, OutboundWebhookResponse, filters, page, page_size
        )


@mcp.tool()
async def trigger_webhook(webhook_id: str, payload: dict | None = None) -> str:
    """触发出站 Webhook，记录一条投递日志。

    注意：此工具仅创建投递日志记录，不实际发送 HTTP 请求。

    Args:
        webhook_id: Webhook UUID（必填）
        payload: 事件载荷（可选）
    """
    async with get_db_session() as db:
        webhook, error = await get_entity_or_error(
            db, OutboundWebhook, uuid.UUID(webhook_id)
        )
        if error:
            return error

        log = WebhookDeliveryLog(
            webhook_id=webhook.id,
            event_type="manual_trigger",
            payload=json.dumps(payload) if payload else None,
            success=False,
            attempts=0,
        )
        db.add(log)
        await db.flush()
        await db.refresh(log)

        resp = WebhookDeliveryLogResponse.model_validate(log).model_dump()
        return (
            f"已记录 Webhook 触发日志: {webhook_id}\n"
            + json.dumps(resp, ensure_ascii=False, default=str)
        )


# --- A29: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.outbound_webhook import OutboundWebhook as _Webhook

_register_policy("list_webhooks", _ToolPolicy(
    resource="settings", action="view", collection=True))
_register_policy("trigger_webhook", _ToolPolicy(
    resource="settings", action="edit", project_source="object",
    model=_Webhook, object_id_argument="webhook_id"))
