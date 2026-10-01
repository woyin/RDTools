"""Calculate date-range people load from visible Work Items and capacity.

The public interface is one read operation. It uses the caller's Work Item
visibility scope, reports incomplete coverage explicitly, and never treats
missing estimates or capacity as zero.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.executor_capacity import ExecutorCapacity
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.projects.workload_schemas import MemberWorkload, ProjectWorkloadResponse
from app.work_items.access import WorkItemPrincipal, visible_work_items_query
from app.workflows.statuses import done_status_keys


@dataclass(slots=True)
class _MemberLoad:
    user: User
    capacity: ExecutorCapacity | None
    planned_hours: float = 0.0
    story_points: float = 0.0
    unknown_estimates: int = 0
    unplanned_items: int = 0
    overdue_items: int = 0
    review_slots_used: int = 0
    review_slots_unplanned: int = 0
    load_complete: bool = True


def _working_dates(
    start: date,
    end: date,
    working_days: set[int],
    unavailable_dates: set[date],
) -> list[date]:
    days: list[date] = []
    current = start
    while current <= end:
        if current.weekday() in working_days and current not in unavailable_dates:
            days.append(current)
        current += timedelta(days=1)
    return days


def _unavailable_dates(capacity: ExecutorCapacity | None) -> set[date]:
    if capacity is None:
        return set()
    dates: set[date] = set()
    for value in capacity.unavailable_dates or []:
        try:
            dates.add(date.fromisoformat(value))
        except (TypeError, ValueError):
            continue
    return dates


def _capacity_hours(
    capacity: ExecutorCapacity | None,
    *,
    date_from: date,
    date_to: date,
    working_days: set[int],
) -> float | None:
    if (
        capacity is None
        or capacity.available_hours_per_day is None
        or capacity.capacity_share is None
    ):
        return None
    available_days = _working_dates(
        date_from,
        date_to,
        working_days,
        _unavailable_dates(capacity),
    )
    return round(
        capacity.available_hours_per_day
        * capacity.capacity_share
        * len(available_days),
        2,
    )


def _item_schedule_days(
    item: WorkItem,
    *,
    as_of: date,
    working_days: set[int],
    unavailable_dates: set[date],
) -> list[date] | None:
    if item.start_date is None or item.due_date is None:
        return None
    if item.due_date < as_of:
        return []
    return _working_dates(
        max(item.start_date, as_of),
        item.due_date,
        working_days,
        unavailable_dates,
    )


async def project_workload(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    user: User,
    date_from: date,
    date_to: date,
    as_of: date,
) -> ProjectWorkloadResponse:
    """Return aggregate hours and separate story points for visible work."""
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    principal = WorkItemPrincipal.from_request(user)
    visible_query = visible_work_items_query(
        principal,
        project_id=project_id,
        limit=None,
    ).order_by(None)
    items = list((await db.scalars(visible_query)).all())
    total_item_count = int(
        await db.scalar(
            select(func.count(WorkItem.id)).where(WorkItem.project_id == project_id)
        )
        or 0
    )
    visibility_complete = len(items) == total_item_count

    member_ids = set(
        (
            await db.scalars(
                select(ProjectMember.user_id).where(
                    ProjectMember.project_id == project_id
                )
            )
        ).all()
    )
    member_ids.add(project.owner_id)
    members = list(
        (
            await db.scalars(
                select(User).where(
                    User.id.in_(member_ids),
                    User.is_active.is_(True),
                    User.user_kind != UserKind.agent.value,
                )
            )
        ).all()
    ) if member_ids else []
    member_by_id = {member.id: member for member in members}

    capacity_rows = list(
        (
            await db.scalars(
                select(ExecutorCapacity).where(
                    ExecutorCapacity.project_id == project_id,
                    ExecutorCapacity.sprint_id.is_(None),
                    ExecutorCapacity.user_id.in_(member_by_id),
                )
            )
        ).all()
    ) if member_by_id else []
    capacity_by_user = {row.user_id: row for row in capacity_rows}
    member_loads = {
        member_id: _MemberLoad(
            user=member,
            capacity=capacity_by_user.get(member_id),
            load_complete=visibility_complete,
        )
        for member_id, member in member_by_id.items()
    }

    sprint_assignment_by_item: dict[uuid.UUID, tuple[uuid.UUID | None, uuid.UUID | None]] = {}
    visible_ids = [item.id for item in items]
    if visible_ids:
        assignment_rows = (
            await db.execute(
                select(
                    SprintItem.work_item_id,
                    SprintItem.assignee_id,
                    SprintItem.reviewer_id,
                    Sprint.status,
                )
                .join(Sprint, Sprint.id == SprintItem.sprint_id)
                .where(
                    Sprint.project_id == project_id,
                    Sprint.status.in_(("planning", "active")),
                    SprintItem.work_item_id.in_(visible_ids),
                )
            )
        ).all()
        for item_id, assignee_id, reviewer_id, sprint_status in assignment_rows:
            previous = sprint_assignment_by_item.get(item_id)
            if previous is None or sprint_status == "active":
                sprint_assignment_by_item[item_id] = (assignee_id, reviewer_id)

    done_keys = await done_status_keys(db, project_id)
    working_days = set(project.working_days or [0, 1, 2, 3, 4])
    unassigned_count = 0
    agent_count = 0

    for item in items:
        if item.status in done_keys:
            continue
        sprint_assignee, reviewer_id = sprint_assignment_by_item.get(
            item.id, (None, None)
        )
        reviewer_load = member_loads.get(reviewer_id) if reviewer_id else None
        if reviewer_load is not None:
            review_days = _item_schedule_days(
                item,
                as_of=as_of,
                working_days=working_days,
                unavailable_dates=_unavailable_dates(reviewer_load.capacity),
            )
            if review_days is None:
                reviewer_load.review_slots_unplanned += 1
            elif any(date_from <= day <= date_to for day in review_days):
                reviewer_load.review_slots_used += 1

        assignee_id = sprint_assignee or item.owner_id
        if assignee_id is None:
            unassigned_count += 1
            continue

        member_load = member_loads.get(assignee_id)
        if member_load is None:
            assigned_user = await db.get(User, assignee_id)
            if assigned_user and assigned_user.user_kind == UserKind.agent.value:
                agent_count += 1
            else:
                unassigned_count += 1
            continue

        if item.story_points is not None:
            member_load.story_points += float(item.story_points)

        estimate = item.remaining_estimate
        if estimate is None:
            member_load.unknown_estimates += 1
            member_load.load_complete = False
            continue

        unavailable_dates = _unavailable_dates(member_load.capacity)
        scheduled_days = _item_schedule_days(
            item,
            as_of=as_of,
            working_days=working_days,
            unavailable_dates=unavailable_dates,
        )
        if scheduled_days is None:
            member_load.unplanned_items += 1
            member_load.load_complete = False
            continue
        if item.due_date is not None and item.due_date < as_of:
            member_load.overdue_items += 1
            member_load.load_complete = False
            continue
        if not scheduled_days:
            member_load.unplanned_items += 1
            member_load.load_complete = False
            continue

        hours_per_day = float(estimate) / len(scheduled_days)
        member_load.planned_hours += hours_per_day * sum(
            date_from <= day <= date_to for day in scheduled_days
        )

    rows: list[MemberWorkload] = []
    for member_id, load in member_loads.items():
        capacity_hours = _capacity_hours(
            load.capacity,
            date_from=date_from,
            date_to=date_to,
            working_days=working_days,
        )
        complete = load.load_complete and visibility_complete
        overloaded: bool | None
        if capacity_hours is None:
            overloaded = None
        elif load.planned_hours > capacity_hours:
            overloaded = True
        elif complete:
            overloaded = False
        else:
            overloaded = None
        rows.append(
            MemberWorkload(
                user_id=member_id,
                user_name=load.user.full_name or load.user.username,
                capacity_share=(
                    load.capacity.capacity_share if load.capacity else None
                ),
                capacity_hours=capacity_hours,
                planned_hours=round(load.planned_hours, 2),
                story_points=round(load.story_points, 2),
                overloaded=overloaded,
                load_complete=complete,
                visibility_complete=visibility_complete,
                unknown_estimate_count=load.unknown_estimates,
                unplanned_work_item_count=load.unplanned_items,
                overdue_work_item_count=load.overdue_items,
                review_slots_used=load.review_slots_used,
                review_slots_capacity=(
                    load.capacity.max_review_slots if load.capacity else None
                ),
                review_slots_unplanned_count=load.review_slots_unplanned,
            )
        )
    rows.sort(key=lambda row: (row.user_name.casefold(), str(row.user_id)))

    return ProjectWorkloadResponse(
        project_id=project_id,
        date_from=date_from,
        date_to=date_to,
        as_of=as_of,
        working_days=sorted(working_days),
        visibility_complete=visibility_complete,
        unassigned_work_item_count=unassigned_count,
        agent_work_item_count=agent_count,
        members=rows,
    )
