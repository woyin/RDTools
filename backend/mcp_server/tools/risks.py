"""风险警报（RiskAlert）MCP 工具。

提供风险警报的查询能力。
"""

import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import noload

from mcp_server.server import mcp
from mcp_server.session import get_db_session

from app.models.risk_alert import RiskAlert
from app.risks.schemas import RiskAlertResponse


@mcp.tool()
async def list_risks(
    project_id: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> str:
    """列出风险警报。支持按项目、严重程度和状态筛选。

    Args:
        project_id: 项目 UUID（可选）
        severity: 严重程度（low/medium/high/critical）（可选）
        status: 状态（active/acknowledged/resolved/dismissed）（可选）
        page: 页码，默认 1
        page_size: 每页数量，默认 20
    """
    async with get_db_session() as db:
        stmt = select(RiskAlert).options(noload("*")).order_by(RiskAlert.created_at.desc())
        count_stmt = select(func.count()).select_from(RiskAlert)
        if project_id is not None:
            stmt = stmt.where(RiskAlert.project_id == uuid.UUID(project_id))
            count_stmt = count_stmt.where(RiskAlert.project_id == uuid.UUID(project_id))
        if severity is not None:
            stmt = stmt.where(RiskAlert.severity == severity)
            count_stmt = count_stmt.where(RiskAlert.severity == severity)
        if status is not None:
            stmt = stmt.where(RiskAlert.status == status)
            count_stmt = count_stmt.where(RiskAlert.status == status)
        total = (await db.execute(count_stmt)).scalar() or 0
        stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        result = await db.execute(stmt)
        items = result.scalars().all()
        data = [RiskAlertResponse.model_validate(item).model_dump() for item in items]
        return json.dumps(
            {"items": data, "page": page, "page_size": len(data), "total": total},
            ensure_ascii=False,
            default=str,
        )


# --- A29: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

_register_policy("list_risks", _ToolPolicy(
    resource="issues", action="view", collection=True))
