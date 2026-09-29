"""报告导出（Report）MCP 工具。

提供 Sprint 报告和缺陷报告的导出能力。
"""

import json
import uuid

from sqlalchemy import func, select

from mcp_server.server import mcp
from mcp_server.session import get_db_session
from mcp_server.tools._helpers import format_error

from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem


@mcp.tool()
async def export_sprint_report(
    sprint_id: str,
    report_type: str = "burndown",
) -> str:
    """导出 Sprint 报告，支持燃尽图、燃起图等报告类型。

    Args:
        sprint_id: Sprint UUID（必填）
        report_type: 报告类型（burndown/burnup），默认 burndown
    """
    async with get_db_session() as db:
        stmt = (
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == uuid.UUID(sprint_id))
            .order_by(SprintSnapshot.snapshot_date)
        )
        result = await db.execute(stmt)
        snapshots = result.scalars().all()

        if not snapshots:
            return format_error("未找到 Sprint 快照数据", "sprint_id", sprint_id)

        data = [
            {
                "date": str(s.snapshot_date),
                "total_items": s.total_items,
                "completed_items": s.completed_items,
                "total_points": s.total_points,
                "completed_points": s.completed_points,
                "remaining_hours": s.remaining_hours,
            }
            for s in snapshots
        ]

        return json.dumps(
            {
                "sprint_id": sprint_id,
                "report_type": report_type,
                "data_points": data,
                "total_snapshots": len(data),
            },
            ensure_ascii=False,
            default=str,
        )


@mcp.tool()
async def export_defect_report(
    project_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> str:
    """导出项目的缺陷报告，可按日期范围筛选。

    Args:
        project_id: 项目 UUID（必填）
        date_from: 起始日期（可选，格式 YYYY-MM-DD）
        date_to: 结束日期（可选，格式 YYYY-MM-DD）
    """

    async with get_db_session() as db:
        # JR-M06: defects are bug-type work items.
        base_filter = [
            WorkItem.project_id == uuid.UUID(project_id),
            WorkItem.type == "bug",
        ]
        if date_from is not None:
            base_filter.append(WorkItem.created_at >= date_from)
        if date_to is not None:
            base_filter.append(WorkItem.created_at <= date_to + " 23:59:59")

        severity_stmt = (
            select(WorkItem.severity, func.count().label("cnt"))
            .where(*base_filter)
            .group_by(WorkItem.severity)
        )
        sev_result = (await db.execute(severity_stmt)).all()
        severity_counts = {row.severity or "unknown": row.cnt for row in sev_result}

        status_stmt = (
            select(WorkItem.status, func.count().label("cnt"))
            .where(*base_filter)
            .group_by(WorkItem.status)
        )
        status_result = (await db.execute(status_stmt)).all()
        status_counts = {row.status or "unknown": row.cnt for row in status_result}

        total = sum(severity_counts.values())

        return json.dumps(
            {
                "project_id": project_id,
                "total_defects": total,
                "severity_distribution": severity_counts,
                "status_distribution": status_counts,
                "date_from": date_from,
                "date_to": date_to,
            },
            ensure_ascii=False,
            default=str,
        )


# --- A31: tool authorization registrations -----------------------------------

from mcp_server.tool_policy import ToolPolicy as _ToolPolicy
from mcp_server.tool_policy import register_policy as _register_policy

from app.models.sprint import Sprint as _Sprint

# Reports are scoped to the sprint's project: source data cannot come from
# a project the caller cannot see.
_register_policy("export_sprint_report", _ToolPolicy(
    resource="analytics", action="view", project_source="object",
    model=_Sprint, object_id_argument="sprint_id"))
_register_policy("export_defect_report", _ToolPolicy(
    resource="analytics", action="view", collection=True))
