"""通知（Notification）MCP 工具。

提供通知的查询和通知偏好设置能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select

from mcp_server.server import mcp
from mcp_server.session import get_current_user, get_db_session
from mcp_server.tools._helpers import (
    format_confirmation,
    format_error,
    get_entity_or_error,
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
    """列出当前调用者自己的通知（个人数据，不提供跨用户读取）。

    Args:
        user_id: 接收用户 UUID（可选；传他人 ID 会被拒绝）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    caller = get_current_user()
    if caller is None:
        return format_error("未认证：缺少调用身份")

    async with get_db_session() as db:
        stmt = select(Notification).order_by(Notification.created_at.desc())
        count_stmt = select(func.count()).select_from(Notification)
        # Personal data: an MCP caller only ever sees their own notifications;
        # a user_id argument pointing at someone else is refused, not ignored.
        recipient = caller.id
        if user_id is not None and uuid.UUID(user_id) != caller.id:
            return format_error("只能查看自己的通知", "user_id", user_id)
        stmt = stmt.where(Notification.recipient_id == recipient)
        count_stmt = count_stmt.where(Notification.recipient_id == recipient)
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


# --- A30: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

# Notifications are personal: the list tool scopes to the caller itself.
_register_policy("list_notifications", _ToolPolicy(
    resource="interactions", action="view", collection=True))
_register_policy("update_notification_preferences", _ToolPolicy(
    resource="interactions", action="edit", project_source="object",
    model=None, object_id_argument="preference_id"))
