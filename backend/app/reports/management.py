"""Permission-scoped project management aggregates backed by current records."""

from __future__ import annotations

import csv
import io
import uuid
from collections import defaultdict
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.models.milestone import Milestone
from app.models.project import Project
from app.models.time_log import TimeLog
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink
from app.projects.workload import project_workload
from app.reports.management_schemas import (
    BlockedManagementItem,
    DailyActualHours,
    ManagementDefects,
    ManagementMilestone,
    ManagementRiskItem,
    ManagementWorkHours,
    PersonActualHours,
    ProjectManagementReport,
)
from app.work_items.access import WorkItemPrincipal, visible_work_items_query
from app.workflows.statuses import list_project_statuses


def _counts(values: list[str | None]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for value in values:
        counts[value or "unspecified"] += 1
    return dict(sorted(counts.items()))


def _date_value(value: date | datetime | None) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value


def _overlaps_report_window(item: WorkItem, date_from: date, date_to: date) -> bool:
    start = item.start_date or item.due_date
    end = item.due_date or item.start_date
    if start is None or end is None:
        return False
    return start <= date_to and end >= date_from


async def build_project_management_report(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user: User,
    date_from: date,
    date_to: date,
    as_of: date,
) -> ProjectManagementReport:
    """Build totals from visible work items, time logs, links and milestones."""
    if date_to < date_from:
        raise HTTPException(status_code=422, detail="结束日期不能早于开始日期")
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    visible_items, visible_by_id, visible_ids, visibility_complete = (
        await _report_visibility(db, project_id, user)
    )

    project_statuses = await list_project_statuses(db, project_id)
    category_by_status = {row.key: row.category for row in project_statuses}
    current_open_items = [
        item for item in visible_items if not _is_done_item(item, category_by_status)
    ]
    window_items = [
        item for item in current_open_items if _overlaps_report_window(item, date_from, date_to)
    ]
    unplanned_item_count = sum(
        item.start_date is None and item.due_date is None for item in current_open_items
    )
    original_known = [item.original_estimate for item in window_items if item.original_estimate is not None]
    remaining_known = [item.remaining_estimate for item in window_items if item.remaining_estimate is not None]

    time_logs, daily_actual, actual_by_person = await _report_time_logs(
        db, visible_ids, date_from, date_to
    )

    workload = await project_workload(
        db,
        project_id=project_id,
        user=user,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of,
    )

    overdue_items = _report_overdue_items(current_open_items, as_of)

    blocked_items = await _report_blocked_items(
        db,
        project_id,
        visible_ids,
        visible_by_id,
        current_open_items,
        category_by_status,
    )

    milestone_rows = await _report_milestones(
        db, project_id, visible_items, category_by_status
    )

    defects = _report_defects(visible_items, date_from, date_to, category_by_status)

    warnings = _report_warnings(
        visibility_complete=visibility_complete,
        has_time_logs=bool(time_logs),
        window_item_count=len(window_items),
        original_known_count=len(original_known),
        remaining_known_count=len(remaining_known),
        unplanned_item_count=unplanned_item_count,
    )

    return ProjectManagementReport(
        project_id=project_id,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of,
        visible_work_item_count=len(visible_items),
        visibility_complete=visibility_complete,
        work_hours=ManagementWorkHours(
            original_estimate_hours=round(sum(float(value) for value in original_known), 2),
            remaining_estimate_hours=round(sum(float(value) for value in remaining_known), 2),
            actual_hours=round(sum(float(log.hours) for log in time_logs), 2),
            unestimated_original_count=len(window_items) - len(original_known),
            unestimated_remaining_count=len(window_items) - len(remaining_known),
            unplanned_item_count=unplanned_item_count,
            daily_actual=daily_actual,
            actual_by_person=actual_by_person,
        ),
        workload=workload,
        overdue_items=overdue_items,
        blocked_items=blocked_items,
        milestones=milestone_rows,
        defects=defects,
        warnings=warnings,
    )


async def _report_visibility(
    db: AsyncSession, project_id: uuid.UUID, user: User
) -> tuple[list[WorkItem], dict[uuid.UUID, WorkItem], set[uuid.UUID], bool]:
    """Load the caller-visible items and whether that scope is the whole project."""
    principal = WorkItemPrincipal.from_request(user)
    visible_items = list((await db.scalars(
        visible_work_items_query(principal, project_id=project_id, limit=None).order_by(None)
    )).all())
    visible_by_id = {item.id: item for item in visible_items}
    visible_ids = set(visible_by_id)
    total_item_count = int(await db.scalar(
        select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
    ) or 0)
    return visible_items, visible_by_id, visible_ids, len(visible_items) == total_item_count


def _is_done_item(item: WorkItem, category_by_status: dict[str, str]) -> bool:
    """Whether an item sits in a done category for this project."""
    return category_by_status.get(item.status, "todo") == "done"


async def _report_time_logs(
    db: AsyncSession,
    visible_ids: set[uuid.UUID],
    date_from: date,
    date_to: date,
) -> tuple[list[TimeLog], list[DailyActualHours], list[PersonActualHours]]:
    """Load the window time logs and aggregate them by day and by person."""
    time_logs = list((await db.scalars(
        select(TimeLog)
        .where(
            TimeLog.work_item_id.in_(visible_ids),
            TimeLog.logged_date >= date_from,
            TimeLog.logged_date <= date_to,
        )
        .order_by(TimeLog.logged_date, TimeLog.id)
    )).all()) if visible_ids else []
    daily_hours: dict[date, float] = defaultdict(float)
    daily_counts: dict[date, int] = defaultdict(int)
    person_hours: dict[uuid.UUID, float] = defaultdict(float)
    person_counts: dict[uuid.UUID, int] = defaultdict(int)
    for log in time_logs:
        daily_hours[log.logged_date] += float(log.hours)
        daily_counts[log.logged_date] += 1
        person_hours[log.user_id] += float(log.hours)
        person_counts[log.user_id] += 1
    person_ids = set(person_hours)
    log_users = {
        user_row.id: user_row
        for user_row in (await db.scalars(select(User).where(User.id.in_(person_ids)))).all()
    } if person_ids else {}
    actual_by_person = [
        PersonActualHours(
            user_id=user_id,
            user_name=(log_users[user_id].full_name or log_users[user_id].username)
            if user_id in log_users else "未知用户",
            hours=round(person_hours[user_id], 2),
            log_count=person_counts[user_id],
        )
        for user_id in sorted(person_ids, key=str)
    ]
    daily_actual = [
        DailyActualHours(
            logged_date=logged_date,
            hours=round(daily_hours[logged_date], 2),
            log_count=daily_counts[logged_date],
        )
        for logged_date in sorted(daily_hours)
    ]
    return time_logs, daily_actual, actual_by_person


def _report_overdue_items(
    current_open_items: list[WorkItem], as_of: date
) -> list[ManagementRiskItem]:
    """Open items whose due date is already before the as-of date."""
    overdue_items = [
        ManagementRiskItem(
            work_item_id=item.id,
            key=item.key,
            title=item.title,
            status=item.status,
            due_date=item.due_date,
            owner_name=(item.owner.full_name or item.owner.username) if item.owner else None,
        )
        for item in current_open_items
        if item.due_date is not None and item.due_date < as_of
    ]
    overdue_items.sort(key=lambda item: (item.due_date or date.max, item.key or ""))
    return overdue_items


async def _report_blocked_items(
    db: AsyncSession,
    project_id: uuid.UUID,
    visible_ids: set[uuid.UUID],
    visible_by_id: dict[uuid.UUID, WorkItem],
    current_open_items: list[WorkItem],
    category_by_status: dict[str, str],
) -> list[BlockedManagementItem]:
    """Open items held up by another open item, split by blocker visibility."""
    source_item = aliased(WorkItem)
    target_item = aliased(WorkItem)
    links = list((await db.scalars(
        select(WorkItemLink)
        .join(source_item, source_item.id == WorkItemLink.source_id)
        .join(target_item, target_item.id == WorkItemLink.target_id)
        .where(
            source_item.project_id == project_id,
            target_item.project_id == project_id,
            WorkItemLink.link_type.in_(("blocks", "blocked_by")),
            or_(WorkItemLink.source_id.in_(visible_ids), WorkItemLink.target_id.in_(visible_ids)),
        )
    )).all()) if visible_ids else []
    blockers_by_item: dict[uuid.UUID, list[str]] = defaultdict(list)
    hidden_blockers_by_item: dict[uuid.UUID, int] = defaultdict(int)
    for link in links:
        _record_blocker(
            link,
            visible_by_id,
            category_by_status,
            blockers_by_item,
            hidden_blockers_by_item,
        )

    blocked_items = [
        BlockedManagementItem(
            work_item_id=item.id,
            key=item.key,
            title=item.title,
            status=item.status,
            due_date=item.due_date,
            owner_name=(item.owner.full_name or item.owner.username) if item.owner else None,
            blocker_titles=sorted(set(blockers_by_item.get(item.id, []))),
            restricted_blocker_count=hidden_blockers_by_item.get(item.id, 0),
        )
        for item in current_open_items
        if blockers_by_item.get(item.id) or hidden_blockers_by_item.get(item.id)
    ]
    blocked_items.sort(key=lambda item: (item.due_date or date.max, item.key or ""))
    return blocked_items


def _record_blocker(
    link: WorkItemLink,
    visible_by_id: dict[uuid.UUID, WorkItem],
    category_by_status: dict[str, str],
    blockers_by_item: dict[uuid.UUID, list[str]],
    hidden_blockers_by_item: dict[uuid.UUID, int],
) -> None:
    """Record one dependency edge as a visible or a restricted blocker."""
    if link.link_type == "blocks":
        blocker_id, blocked_id = link.source_id, link.target_id
    else:
        blocked_id, blocker_id = link.source_id, link.target_id
    blocked_item = visible_by_id.get(blocked_id)
    if blocked_item is None or _is_done_item(blocked_item, category_by_status):
        return
    blocker_item = visible_by_id.get(blocker_id)
    if blocker_item is None:
        hidden_blockers_by_item[blocked_id] += 1
    elif not _is_done_item(blocker_item, category_by_status):
        blockers_by_item[blocked_id].append(blocker_item.key or blocker_item.title)


async def _report_milestones(
    db: AsyncSession,
    project_id: uuid.UUID,
    visible_items: list[WorkItem],
    category_by_status: dict[str, str],
) -> list[ManagementMilestone]:
    """Milestone rows with completion counts over the visible items."""
    milestones = list((await db.scalars(
        select(Milestone).where(Milestone.project_id == project_id).order_by(Milestone.due_date, Milestone.name)
    )).all())
    milestone_items: dict[uuid.UUID, list[WorkItem]] = defaultdict(list)
    for item in visible_items:
        if item.milestone_id:
            milestone_items[item.milestone_id].append(item)
    return [
        ManagementMilestone(
            milestone_id=milestone.id,
            name=milestone.name,
            status=milestone.status,
            due_date=_date_value(milestone.due_date),
            item_count=len(milestone_items.get(milestone.id, [])),
            completed_item_count=sum(
                _is_done_item(item, category_by_status)
                for item in milestone_items.get(milestone.id, [])
            ),
            open_item_count=sum(
                not _is_done_item(item, category_by_status)
                for item in milestone_items.get(milestone.id, [])
            ),
        )
        for milestone in milestones
    ]


def _report_defects(
    visible_items: list[WorkItem],
    date_from: date,
    date_to: date,
    category_by_status: dict[str, str],
) -> ManagementDefects:
    """Defect counts for bugs created inside the report window."""
    defect_items = [
        item for item in visible_items
        if item.type == "bug"
        and date_from <= item.created_at.date() <= date_to
    ]
    return ManagementDefects(
        total=len(defect_items),
        by_type=_counts([item.type for item in defect_items]),
        by_severity=_counts([item.severity for item in defect_items]),
        by_resolution=_counts([item.resolution for item in defect_items]),
        by_status_category=_counts([category_by_status.get(item.status, "todo") for item in defect_items]),
        by_priority=_counts([item.priority for item in defect_items]),
    )


def _report_warnings(
    *,
    visibility_complete: bool,
    has_time_logs: bool,
    window_item_count: int,
    original_known_count: int,
    remaining_known_count: int,
    unplanned_item_count: int,
) -> list[str]:
    """Explain how the report numbers are scoped for this caller."""
    warnings: list[str] = []
    if not visibility_complete:
        warnings.append("当前身份只能查看部分项目事项；工时、负荷、依赖、里程碑和缺陷数字只统计可见记录。")
    if not has_time_logs:
        warnings.append("所选日期区间没有已登记工时；实际工时为 0，未生成历史曲线。")
    if remaining_known_count != window_item_count:
        warnings.append(f"日期区间内有 {window_item_count - remaining_known_count} 项缺少剩余工时估算。")
    if original_known_count != window_item_count:
        warnings.append(f"日期区间内有 {window_item_count - original_known_count} 项缺少原始工时估算。")
    if unplanned_item_count:
        warnings.append(f"有 {unplanned_item_count} 项没有计划日期，未计入区间工时估算。")
    warnings.append("工时历史仅由实际工时记录按登记日期汇总；当前估算未回填为历史曲线。")
    return warnings


def project_management_report_csv(report: ProjectManagementReport) -> str:
    """Export the same already-authorized report rows shown by the UI."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["类别", "日期", "事项/人员", "指标", "值"])
    hours = report.work_hours
    writer.writerow(["工时汇总", "", "项目", "原始估算工时", hours.original_estimate_hours])
    writer.writerow(["工时汇总", "", "项目", "剩余估算工时", hours.remaining_estimate_hours])
    writer.writerow(["工时汇总", "", "项目", "实际工时", hours.actual_hours])
    for point in hours.daily_actual:
        writer.writerow(["每日实际工时", point.logged_date, "", "工时", point.hours])
    for person in hours.actual_by_person:
        writer.writerow(["人员实际工时", "", person.user_name, "工时", person.hours])
    for person in report.workload.members:
        writer.writerow(["人员负荷", f"{report.date_from}–{report.date_to}", person.user_name, "剩余估算负荷小时", person.planned_hours])
        writer.writerow(["人员负荷", f"{report.date_from}–{report.date_to}", person.user_name, "故事点", person.story_points])
    for item in report.overdue_items:
        writer.writerow(["超期事项", item.due_date or "", item.key or item.title, "状态", item.status])
    for item in report.blocked_items:
        writer.writerow(["阻塞事项", item.due_date or "", item.key or item.title, "阻塞项", "; ".join(item.blocker_titles) or f"{item.restricted_blocker_count} 项不可见依赖"])
    for milestone in report.milestones:
        writer.writerow(["里程碑", milestone.due_date or "", milestone.name, "事项完成/总数", f"{milestone.completed_item_count}/{milestone.item_count}"])
    for group_name, group in (
        ("缺陷类型", report.defects.by_type),
        ("缺陷严重度", report.defects.by_severity),
        ("缺陷解决结果", report.defects.by_resolution),
        ("缺陷状态分类", report.defects.by_status_category),
        ("缺陷优先级", report.defects.by_priority),
    ):
        for name, count in group.items():
            writer.writerow([group_name, f"{report.date_from}–{report.date_to}", name, "事项数", count])
    for warning in report.warnings:
        writer.writerow(["说明", "", "", "口径", warning])
    return output.getvalue()
