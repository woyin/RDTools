"""通知（Notification）MCP 工具。

提供通知的查询和通知偏好设置能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import (
    format_confirmation,
    format_error,
    get_entity_or_error,
    update_and_respond,
)

from app.models.notification import Notification
from app.models.notification_preference import NotificationPreference
from app.notifications.schemas import NotificationResponse


@mcp.tool()
async def list_notifications(
    user_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出通知。可按接收用户筛选。

    Args:
        user_id: 接收用户 UUID（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        stmt = select(Notification).order_by(Notification.created_at.desc())
        count_stmt = select(func.count()).select_from(Notification)
        if user_id is not None:
            stmt = stmt.where(Notification.recipient_id == uuid.UUID(user_id))
            count_stmt = count_stmt.where(Notification.recipient_id == uuid.UUID(user_id))
        total = (await db.execute(count_stmt)).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [NotificationResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def update_notification_preferences(
    preference_id: str,
    enabled: bool | None = None,
    channels: str | None = None,
) -> str:
    """更新通知偏好设置。

    Args:
        preference_id: 通知偏好 UUID（必填）
        enabled: 是否启用（可选）
        channels: 通知渠道配置（可选）
    """
    data: dict[str, Any] = {}
    if enabled is not None:
        data["enabled"] = enabled
    if channels is not None:
        data["channels"] = channels

    if not data:
        return format_error("至少需要提供一个要更新的字段")

    async with get_db_session() as db:
        item, error = await get_entity_or_error(
            db, NotificationPreference, uuid.UUID(preference_id)
        )
        if error:
            return error
        for key, value in data.items():
            setattr(item, key, value)
        await db.flush()
        await db.refresh(item)
        return format_confirmation(
            "NotificationPreference", str(preference_id), "更新"
        )
