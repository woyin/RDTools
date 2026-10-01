"""JR-U12 fixed data set: every sprint chart point reconciles to snapshots."""

from datetime import date, timedelta

import pytest

from app.models.sprint import Sprint
from app.models.sprint_snapshot import SprintSnapshot
from app.sprint_reports.service import SprintReportService


@pytest.mark.asyncio
async def test_sprint_reports_reconcile_scope_points_categories_and_changes(
    db_session, seed_project
):
    first_day = date(2026, 9, 28)
    sprint = Sprint(
        project_id=seed_project.id,
        name="固定数据集",
        status="completed",
        start_date=first_day,
        end_date=first_day + timedelta(days=2),
    )
    db_session.add(sprint)
    await db_session.flush()

    snapshots = [
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=first_day,
            total_items=4,
            completed_items=1,
            total_points=10,
            completed_points=2,
            snapshot_items=[
                {"work_item_id": "a", "story_points": 3, "category": "todo"},
                {"work_item_id": "b", "story_points": 5, "category": "in_progress"},
                {"work_item_id": "c", "story_points": 2, "category": "done"},
                {"work_item_id": "d", "story_points": None, "category": "todo"},
            ],
        ),
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=first_day + timedelta(days=1),
            total_items=5,
            completed_items=2,
            total_points=14,
            completed_points=5,
            snapshot_items=[
                {"work_item_id": "a", "story_points": 3, "category": "done"},
                {"work_item_id": "b", "story_points": 5, "category": "in_progress"},
                {"work_item_id": "c", "story_points": 2, "category": "done"},
                {"work_item_id": "d", "story_points": None, "category": "todo"},
                {"work_item_id": "e", "story_points": 4, "category": "todo"},
            ],
        ),
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=first_day + timedelta(days=2),
            total_items=4,
            completed_items=1,
            total_points=13,
            completed_points=2,
            snapshot_items=[
                {"work_item_id": "b", "story_points": 7, "category": "in_progress"},
                {"work_item_id": "c", "story_points": 2, "category": "done"},
                {"work_item_id": "d", "story_points": None, "category": "todo"},
                {"work_item_id": "e", "story_points": 4, "category": "todo"},
            ],
        ),
    ]
    db_session.add_all(snapshots)
    await db_session.flush()

    service = SprintReportService(db_session)
    burndown = await service.get_burndown(sprint.id)
    assert burndown.total_points == 10
    assert [point["points"] for point in burndown.ideal_line] == [10, 5, 0]
    assert [point["points"] for point in burndown.actual_line] == [8, 9, 11]
    assert [point["unknown_story_points_count"] for point in burndown.actual_line] == [1, 1, 1]
    assert burndown.scope_change_line[0] == {
        "date": (first_day + timedelta(days=1)).isoformat(),
        "added_items": 1,
        "added_points": 4,
        "added_unknown_story_points_count": 0,
        "removed_items": 0,
        "removed_points": 0,
        "removed_unknown_story_points_count": 0,
        "estimate_adjustment_points": 0,
        "unknown_estimate_adjustment_count": 0,
        "net_scope_points": 4,
    }
    assert burndown.scope_change_line[1]["removed_items"] == 1
    assert burndown.scope_change_line[1]["removed_points"] == 3
    assert burndown.scope_change_line[1]["estimate_adjustment_points"] == 2
    assert burndown.history_warning == "快照中有 3 条事项缺少故事点估算，图表合计只包含已估算事项。"

    burnup = await service.get_burnup(sprint.id)
    assert [point["points"] for point in burnup.scope_line] == [10, 14, 13]
    assert [point["points"] for point in burnup.completed_line] == [2, 5, 2]
    assert burnup.scope_change_line == burndown.scope_change_line

    flow = await service.get_cumulative_flow(sprint.id)
    assert [
        (point.todo, point.in_progress, point.done)
        for point in flow.data_points
    ] == [(2, 1, 1), (2, 1, 2), (2, 1, 1)]
    assert [point.todo_points for point in flow.data_points] == [3, 4, 4]
    assert [point.in_progress_points for point in flow.data_points] == [5, 5, 7]
    assert [point.done_points for point in flow.data_points] == [2, 5, 2]
    assert [point.unknown_story_points_count for point in flow.data_points] == [1, 1, 1]

    velocity = await service.get_velocity(seed_project.id)
    assert velocity.average_velocity == 2
    assert velocity.sprints[0].planned_points == 10
    assert velocity.sprints[0].completed_points == 2
    assert velocity.sprints[0].unknown_story_points_count == 1


@pytest.mark.asyncio
async def test_missing_snapshots_are_unknown_instead_of_invented_history(
    db_session, seed_project
):
    sprint = Sprint(project_id=seed_project.id, name="无快照", status="completed")
    db_session.add(sprint)
    await db_session.flush()

    service = SprintReportService(db_session)
    flow = await service.get_cumulative_flow(sprint.id)
    velocity = await service.get_velocity(seed_project.id)

    assert flow.data_points == []
    assert flow.history_warning == "尚无每日快照，无法生成历史趋势。"
    assert velocity.sprints[0].completed_points is None
    assert velocity.sprints[0].history_available is False
    assert velocity.average_velocity is None
