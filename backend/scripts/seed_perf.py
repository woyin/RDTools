"""Create a rollback-only synthetic project-management dataset for benchmarks.

The caller owns the session transaction. This module never commits, so fixture
rows disappear when the benchmark rolls back, including on errors.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.executor_capacity import CapacityKind, ExecutorCapacity
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.time_log import ActivityType, TimeLog
from app.models.user import User, UserRole
from app.models.work_item import WorkItem, WorkItemPriority, WorkItemStatus, WorkItemType
from app.work_items.ranking import backfill_rank_at


@dataclass(slots=True)
class PerformanceDataset:
    user: User
    project: Project
    items: list[WorkItem]
    item_count: int
    project_count: int
    sprint_count: int


async def seed_performance_dataset(
    session: AsyncSession,
    *,
    project_count: int = 5,
    item_count: int = 5_000,
    sprint_count: int = 20,
) -> PerformanceDataset:
    """Seed balanced project/item/sprint fixtures into the caller's transaction."""

    if project_count < 1 or item_count < project_count or sprint_count < project_count:
        raise ValueError("需要至少一个项目，且事项和迭代数不能少于项目数")
    if item_count % project_count or sprint_count % project_count:
        raise ValueError("工程基准数据量必须能平均分配到各项目")

    suffix = uuid.uuid4().hex[:10]
    user = User(
        username=f"perf-{suffix}",
        email=f"perf-{suffix}@example.test",
        role=UserRole.developer.value,
    )
    session.add(user)
    await session.flush()

    projects = [
        Project(
            name=f"Performance project {index + 1}",
            key=f"PF{suffix[:6].upper()}{index + 1}",
            owner_id=user.id,
        )
        for index in range(project_count)
    ]
    session.add_all(projects)
    await session.flush()

    sprints_per_project = sprint_count // project_count
    sprints_by_project: list[list[Sprint]] = []
    for project_index, project in enumerate(projects):
        sprints = [
            Sprint(
                project_id=project.id,
                name=f"Sprint {index + 1}",
                status=(
                    SprintStatus.active.value
                    if project_index == 0 and index == 0
                    else SprintStatus.planning.value
                    if index == 1
                    else SprintStatus.completed.value
                ),
                start_date=date(2026, 9, 21),
                end_date=date(2026, 10, 2),
            )
            for index in range(sprints_per_project)
        ]
        session.add_all(sprints)
        sprints_by_project.append(sprints)
    await session.flush()

    items_per_project = item_count // project_count
    items_by_project: list[list[WorkItem]] = []
    next_number = 1
    for project_index, project in enumerate(projects):
        project_items = [
            WorkItem(
                project_id=project.id,
                number=index + 1,
                rank=backfill_rank_at(index),
                title=f"Benchmark item {next_number + index}",
                description="Synthetic performance fixture for the project-management baseline.",
                type=(WorkItemType.bug.value if index % 20 == 0 else WorkItemType.task.value),
                status=(
                    WorkItemStatus.in_progress.value
                    if index % 4 == 0
                    else WorkItemStatus.ready_for_planning.value
                ),
                priority=(
                    WorkItemPriority.high.value
                    if index % 5 == 0
                    else WorkItemPriority.medium.value
                ),
                owner_id=user.id,
                reporter_id=user.id,
                start_date=date(2026, 9, 1),
                due_date=date(2026, 10, 2),
                severity="major" if index % 20 == 0 else None,
                original_estimate=4.0,
                remaining_estimate=2.0,
                story_points=2.0,
                completion_percentage=50.0,
            )
            for index in range(items_per_project)
        ]
        items_by_project.append(project_items)
        session.add_all(project_items)
        next_number += items_per_project
    await session.flush()

    memberships: list[SprintItem] = []
    for project_index, project_items in enumerate(items_by_project):
        project_sprints = sprints_by_project[project_index]
        # Project zero gets 500 active and 100 planned cards so the measured
        # board and backlog both exercise meaningful result sets.
        active_count = min(500, len(project_items)) if project_index == 0 else 0
        planned_count = min(100, max(0, len(project_items) - active_count))
        if active_count and project_sprints:
            memberships.extend(
                SprintItem(sprint_id=project_sprints[0].id, work_item_id=item.id)
                for item in project_items[:active_count]
            )
        if planned_count and len(project_sprints) > 1:
            memberships.extend(
                SprintItem(sprint_id=project_sprints[1].id, work_item_id=item.id)
                for item in project_items[active_count : active_count + planned_count]
            )
    session.add_all(memberships)

    session.add_all(
        ExecutorCapacity(
            project_id=project.id,
            user_id=user.id,
            capacity_kind=CapacityKind.human.value,
            available_hours_per_day=6.0,
            max_review_slots=4,
            capacity_share=0.5,
        )
        for project in projects
    )
    session.add_all(
        TimeLog(
            work_item_id=item.id,
            user_id=user.id,
            hours=1.5,
            logged_date=date(2026, 10, 1),
            activity_type=ActivityType.development.value,
        )
        for project_items in items_by_project
        for item in project_items
    )
    await session.flush()

    return PerformanceDataset(
        user=user,
        project=projects[0],
        items=items_by_project[0],
        item_count=item_count,
        project_count=project_count,
        sprint_count=sprint_count,
    )
