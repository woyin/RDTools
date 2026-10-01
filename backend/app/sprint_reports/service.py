"""Sprint reports built from canonical WorkItem state and persisted snapshots."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sprint import Sprint
from app.models.sprint_snapshot import SprintSnapshot
from app.sprint_reports.schemas import (
    BurndownData,
    BurnupData,
    CumulativeFlowData,
    CumulativeFlowDataPoint,
    VelocityData,
    VelocityDataPoint,
)


def _snapshot_items(snapshot: SprintSnapshot) -> dict[str, dict] | None:
    """Return item facts only for snapshots that recorded them."""
    rows = snapshot.snapshot_items
    if not isinstance(rows, list):
        return None
    result: dict[str, dict] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("work_item_id"), str):
            continue
        result[row["work_item_id"]] = row
    return result


def _snapshot_metrics(snapshot: SprintSnapshot) -> dict:
    items = _snapshot_items(snapshot)
    if items is None:
        total = float(snapshot.total_points or 0)
        completed = float(snapshot.completed_points or 0)
        return {
            "item_count": int(snapshot.total_items or 0),
            "completed_item_count": int(snapshot.completed_items or 0),
            "known_points": total,
            "completed_points": completed,
            "remaining_points": total - completed,
            "unknown_story_points_count": 0,
            "category_counts": None,
            "category_points": None,
        }

    category_counts = {"todo": 0, "in_progress": 0, "done": 0}
    category_points = {"todo": 0.0, "in_progress": 0.0, "done": 0.0}
    known_points = completed_points = remaining_points = 0.0
    unknown_count = 0
    completed_count = 0
    for item in items.values():
        category = item.get("category")
        if category not in category_counts:
            category = "todo"
        category_counts[category] += 1
        points = item.get("story_points")
        if points is None:
            unknown_count += 1
            continue
        value = float(points)
        known_points += value
        category_points[category] += value
        if category == "done":
            completed_points += value
            completed_count += 1
        else:
            remaining_points += value
    return {
        "item_count": len(items),
        "completed_item_count": completed_count,
        "known_points": known_points,
        "completed_points": completed_points,
        "remaining_points": remaining_points,
        "unknown_story_points_count": unknown_count,
        "category_counts": category_counts,
        "category_points": category_points,
    }


def _scope_change(previous: SprintSnapshot, current: SprintSnapshot) -> dict | None:
    previous_items = _snapshot_items(previous)
    current_items = _snapshot_items(current)
    if previous_items is None or current_items is None:
        return None

    added_ids = current_items.keys() - previous_items.keys()
    removed_ids = previous_items.keys() - current_items.keys()
    added_points = sum(
        float(current_items[item_id]["story_points"])
        for item_id in added_ids
        if current_items[item_id].get("story_points") is not None
    )
    removed_points = sum(
        float(previous_items[item_id]["story_points"])
        for item_id in removed_ids
        if previous_items[item_id].get("story_points") is not None
    )
    estimate_adjustment = 0.0
    unknown_adjustments = 0
    for item_id in current_items.keys() & previous_items.keys():
        old_points = previous_items[item_id].get("story_points")
        new_points = current_items[item_id].get("story_points")
        if old_points is None or new_points is None:
            if old_points != new_points:
                unknown_adjustments += 1
        else:
            estimate_adjustment += float(new_points) - float(old_points)

    added_unknown = sum(current_items[item_id].get("story_points") is None for item_id in added_ids)
    removed_unknown = sum(previous_items[item_id].get("story_points") is None for item_id in removed_ids)
    return {
        "date": current.snapshot_date.isoformat(),
        "added_items": len(added_ids),
        "added_points": added_points,
        "added_unknown_story_points_count": added_unknown,
        "removed_items": len(removed_ids),
        "removed_points": removed_points,
        "removed_unknown_story_points_count": removed_unknown,
        "estimate_adjustment_points": estimate_adjustment,
        "unknown_estimate_adjustment_count": unknown_adjustments,
        "net_scope_points": added_points - removed_points + estimate_adjustment,
    }


def _history_warnings(snapshots: list[SprintSnapshot]) -> list[str]:
    if not snapshots:
        return ["尚无每日快照，无法生成历史趋势。"]
    warnings: list[str] = []
    if any(_snapshot_items(snapshot) is None for snapshot in snapshots):
        warnings.append("部分历史快照没有事项明细，范围变化和状态流量无法完整重建。")
    if any(
        current.snapshot_date - previous.snapshot_date > timedelta(days=1)
        for previous, current in zip(snapshots, snapshots[1:])
    ):
        warnings.append("快照日期不连续；缺失日期不会补造数据。")
    unknown = sum(_snapshot_metrics(snapshot)["unknown_story_points_count"] for snapshot in snapshots)
    if unknown:
        warnings.append(f"快照中有 {unknown} 条事项缺少故事点估算，图表合计只包含已估算事项。")
    return warnings


def _report_history_line(snapshots: list[SprintSnapshot], metric: str) -> list[dict]:
    lines: list[dict] = []
    for snapshot in snapshots:
        metrics = _snapshot_metrics(snapshot)
        lines.append({
            "date": snapshot.snapshot_date,
            "points": metrics[metric],
            "item_count": metrics["item_count"],
            "unknown_story_points_count": metrics["unknown_story_points_count"],
        })
    return lines


def _scope_changes(snapshots: list[SprintSnapshot]) -> list[dict]:
    changes: list[dict] = []
    for previous, current in zip(snapshots, snapshots[1:]):
        change = _scope_change(previous, current)
        if change is not None:
            changes.append(change)
    return changes


class SprintReportService:
    """Calculate sprint charts from snapshots without manufacturing history."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def _get_sprint_and_snapshots(
        self, sprint_id: uuid.UUID
    ) -> tuple[Sprint, list[SprintSnapshot]]:
        sprint = await self.db.get(Sprint, sprint_id)
        if sprint is None:
            raise ValueError("迭代不存在")
        result = await self.db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id == sprint_id)
            .order_by(SprintSnapshot.snapshot_date, SprintSnapshot.id)
        )
        return sprint, list(result.scalars().all())

    async def get_burndown(self, sprint_id: uuid.UUID) -> BurndownData:
        sprint, snapshots = await self._get_sprint_and_snapshots(sprint_id)
        warnings = _history_warnings(snapshots)
        detailed = [snapshot for snapshot in snapshots if _snapshot_items(snapshot) is not None]
        initial_snapshot = detailed[0] if detailed else (snapshots[0] if snapshots else None)
        total_points = (
            _snapshot_metrics(initial_snapshot)["known_points"] if initial_snapshot else None
        )

        actual_line = [
            {
                "date": snapshot.snapshot_date.isoformat(),
                "points": _snapshot_metrics(snapshot)["remaining_points"],
                "unknown_story_points_count": _snapshot_metrics(snapshot)["unknown_story_points_count"],
            }
            for snapshot in snapshots
        ]
        scope_change_line = _scope_changes(snapshots)
        if any(_snapshot_items(snapshot) is None for snapshot in snapshots[1:]):
            warnings.append("无法逐日计算所有范围变化；查看每条已记录的变化明细。")

        start = sprint.start_date or (snapshots[0].snapshot_date if snapshots else None)
        end = sprint.end_date or (snapshots[-1].snapshot_date if snapshots else None)
        ideal_line: list[dict] = []
        if start and end and total_points is not None and end >= start:
            total_days = (end - start).days
            for day_index in range(total_days + 1):
                remaining = round(total_points * (1 - day_index / max(total_days, 1)), 2)
                ideal_line.append({
                    "date": (start + timedelta(days=day_index)).isoformat(),
                    "points": 0.0 if total_days == 0 else remaining,
                })
        elif snapshots:
            warnings.append("迭代缺少有效起止日期，无法计算理想燃尽线。")
        if snapshots and not any(
            _snapshot_metrics(snapshot)["item_count"] > _snapshot_metrics(snapshot)["unknown_story_points_count"]
            for snapshot in snapshots
        ):
            warnings.append("没有已估算故事点，燃尽值未知。")

        return BurndownData(
            sprint_id=sprint.id,
            sprint_name=sprint.name,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            total_points=total_points,
            ideal_line=ideal_line,
            actual_line=actual_line,
            scope_change_line=scope_change_line,
            history_warning="；".join(dict.fromkeys(warnings)) or None,
        )

    async def get_burnup(self, sprint_id: uuid.UUID) -> BurnupData:
        sprint, snapshots = await self._get_sprint_and_snapshots(sprint_id)
        warnings = _history_warnings(snapshots)
        scope_line = _report_history_line(snapshots, "known_points")
        completed_line = _report_history_line(snapshots, "completed_points")
        if snapshots and not any(
            _snapshot_metrics(snapshot)["item_count"] > _snapshot_metrics(snapshot)["unknown_story_points_count"]
            for snapshot in snapshots
        ):
            warnings.append("没有已估算故事点，燃起值未知。")
        return BurnupData(
            sprint_id=sprint.id,
            sprint_name=sprint.name,
            start_date=sprint.start_date,
            end_date=sprint.end_date,
            scope_line=scope_line,
            completed_line=completed_line,
            scope_change_line=_scope_changes(snapshots),
            history_warning="；".join(dict.fromkeys(warnings)) or None,
        )

    async def get_velocity(self, project_id: uuid.UUID, limit: int = 10) -> VelocityData:
        result = await self.db.execute(
            select(Sprint)
            .where(Sprint.project_id == project_id, Sprint.status == "completed")
            .order_by(Sprint.end_date.asc(), Sprint.name.asc())
            .limit(limit)
        )
        sprints = list(result.scalars().all())
        sprint_ids = [sprint.id for sprint in sprints]
        snapshot_result = await self.db.execute(
            select(SprintSnapshot)
            .where(SprintSnapshot.sprint_id.in_(sprint_ids))
            .order_by(SprintSnapshot.snapshot_date, SprintSnapshot.id)
        ) if sprint_ids else None
        snapshots_by_sprint: dict[uuid.UUID, list[SprintSnapshot]] = {}
        if snapshot_result is not None:
            for snapshot in snapshot_result.scalars().all():
                snapshots_by_sprint.setdefault(snapshot.sprint_id, []).append(snapshot)

        data_points: list[VelocityDataPoint] = []
        for sprint in sprints:
            snapshots = snapshots_by_sprint.get(sprint.id, [])
            detailed = [snapshot for snapshot in snapshots if _snapshot_items(snapshot) is not None]
            if detailed:
                first = _snapshot_metrics(detailed[0])
                latest = _snapshot_metrics(detailed[-1])
                data_points.append(VelocityDataPoint(
                    sprint_id=sprint.id,
                    sprint_name=sprint.name,
                    planned_points=first["known_points"],
                    completed_points=latest["completed_points"],
                    unknown_story_points_count=latest["unknown_story_points_count"],
                    history_available=True,
                    history_warning=None,
                ))
            elif snapshots:
                first = _snapshot_metrics(snapshots[0])
                latest = _snapshot_metrics(snapshots[-1])
                data_points.append(VelocityDataPoint(
                    sprint_id=sprint.id,
                    sprint_name=sprint.name,
                    planned_points=first["known_points"],
                    completed_points=latest["completed_points"],
                    unknown_story_points_count=0,
                    history_available=True,
                    history_warning="该迭代只有旧版汇总快照，不能还原逐事项状态。",
                ))
            else:
                data_points.append(VelocityDataPoint(
                    sprint_id=sprint.id,
                    sprint_name=sprint.name,
                    planned_points=None,
                    completed_points=None,
                    unknown_story_points_count=0,
                    history_available=False,
                    history_warning="缺少迭代快照，速率未知。",
                ))

        known_velocity = [point.completed_points for point in data_points if point.completed_points is not None]
        average = round(sum(known_velocity) / len(known_velocity), 2) if known_velocity else None
        warnings = [point.history_warning for point in data_points if point.history_warning]
        return VelocityData(
            project_id=project_id,
            sprints=data_points,
            average_velocity=average,
            history_warning="；".join(dict.fromkeys(warnings)) or None,
        )

    async def get_cumulative_flow(self, sprint_id: uuid.UUID) -> CumulativeFlowData:
        sprint, snapshots = await self._get_sprint_and_snapshots(sprint_id)
        warnings = _history_warnings(snapshots)
        data_points: list[CumulativeFlowDataPoint] = []
        for snapshot in snapshots:
            metrics = _snapshot_metrics(snapshot)
            counts = metrics["category_counts"]
            if counts is None:
                continue
            points = metrics["category_points"]
            data_points.append(CumulativeFlowDataPoint(
                date=snapshot.snapshot_date,
                todo=counts["todo"],
                in_progress=counts["in_progress"],
                done=counts["done"],
                todo_points=points["todo"],
                in_progress_points=points["in_progress"],
                done_points=points["done"],
                item_count=metrics["item_count"],
                unknown_story_points_count=metrics["unknown_story_points_count"],
            ))
        if snapshots and not data_points:
            warnings.append("历史快照没有状态分类明细，无法计算真实累积流量。")
        return CumulativeFlowData(
            sprint_id=sprint.id,
            sprint_name=sprint.name,
            data_points=data_points,
            history_warning="；".join(dict.fromkeys(warnings)) or None,
        )
