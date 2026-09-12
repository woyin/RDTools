"""工时记录（TimeLog）MCP 工具。

提供工时记录的查询和创建能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select

from mcp_server.server import mcp
from mcp_server.session import get_db_session, get_current_user
from mcp_server.tools._helpers import (
    create_and_respond,
    format_item,
    get_entity_or_error,
)

from app.models.time_log import TimeLog
from app.time_logs.schemas import TimeLogCreate, TimeLogResponse


@mcp.tool()
async def list_time_logs(
    work_item_id: str,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出指定工作项的工时记录。

    Args:
        work_item_id: 工作项 UUID（必填）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        wid = uuid.UUID(work_item_id)
        total = (await db.execute(
            select(func.count()).select_from(TimeLog).where(TimeLog.work_item_id == wid)
        )).scalar() or 0

        stmt = (
            select(TimeLog)
            .where(TimeLog.work_item_id == wid)
            .order_by(TimeLog.logged_date.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [TimeLogResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def create_time_log(
    work_item_id: str,
    hours: float,
    logged_date: str,
    description: str | None = None,
    activity_type: str = "development",
) -> str:
    """为指定工作项创建工时记录。

    Args:
        work_item_id: 工作项 UUID（必填）
        hours: 工时小时数（必填）
        logged_date: 记录日期，格式 YYYY-MM-DD（必填）
        description: 描述（可选）
        activity_type: 活动类型（development/testing/review/meeting/other），默认 development
    """
    from datetime import date

    data: dict[str, Any] = {
        "work_item_id": uuid.UUID(work_item_id),
        "hours": hours,
        "logged_date": date.fromisoformat(logged_date),
        "activity_type": activity_type,
    }
    if description is not None:
        data["description"] = description

    user = get_current_user()
    if user:
        data["user_id"] = user.id

    async with get_db_session() as db:
        return await create_and_respond(
            db, TimeLog, TimeLogResponse, data, identifier_field="description"
        )


# --- A18: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.work_item import WorkItem as _WorkItem

# TimeLog has no project column: resolve the project via the parent work item.
_register_policy("list_time_logs", _ToolPolicy(
    resource="work_items", action="view", project_source="object",
    model=_WorkItem, object_id_argument="work_item_id", collection=True))
_register_policy("create_time_log", _ToolPolicy(
    resource="work_items", action="edit", project_source="object",
    model=_WorkItem, object_id_argument="work_item_id"))
