"""审计日志（AuditLog）MCP 工具。

提供审计日志的查询能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select

from mcp_server.server import mcp
from mcp_server.session import get_current_user, get_db_session

from mcp_server.tools._helpers import format_error

from app.models.audit_log import AuditLog
from app.audit_logs.schemas import AuditLogResponse


@mcp.tool()
async def list_audit_logs(
    action: str | None = None,
    entity_type: str | None = None,
    user_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """查询审计日志。支持按操作、实体类型、用户和日期范围筛选。

    Args:
        action: 操作类型（可选）
        entity_type: 实体类型（可选）
        user_id: 用户 UUID（可选）
        date_from: 起始日期（可选，格式 YYYY-MM-DD）
        date_to: 结束日期（可选，格式 YYYY-MM-DD）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    caller = get_current_user()
    if caller is None:
        return format_error("未认证：缺少调用身份")
    from app.models.user import UserRole

    if caller.role != UserRole.admin.value:
        return format_error("审计日志仅系统管理员可查询")

    async with get_db_session() as db:
        stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
        count_stmt = select(func.count()).select_from(AuditLog)
        if action is not None:
            stmt = stmt.where(AuditLog.action == action)
            count_stmt = count_stmt.where(AuditLog.action == action)
        if entity_type is not None:
            stmt = stmt.where(AuditLog.entity_type == entity_type)
            count_stmt = count_stmt.where(AuditLog.entity_type == entity_type)
        if user_id is not None:
            stmt = stmt.where(AuditLog.user_id == uuid.UUID(user_id))
            count_stmt = count_stmt.where(AuditLog.user_id == uuid.UUID(user_id))
        if date_from is not None:
            stmt = stmt.where(AuditLog.created_at >= date_from)
            count_stmt = count_stmt.where(AuditLog.created_at >= date_from)
        if date_to is not None:
            stmt = stmt.where(AuditLog.created_at <= date_to + " 23:59:59")
            count_stmt = count_stmt.where(AuditLog.created_at <= date_to + " 23:59:59")
        total = (await db.execute(count_stmt)).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [AuditLogResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


# --- A31: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

# Audit logs are admin-only: enforced at the guard with the settings admin
# action (see authorize_tool_call callers); declared here for completeness.
_register_policy("list_audit_logs", _ToolPolicy(
    resource="settings", action="view", collection=True))
