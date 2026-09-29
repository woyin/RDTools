"""Extra sprint-reports service tests: missing sprint, snapshot and item-based flow."""

import uuid
from datetime import date, timedelta

import pytest
import pytest_asyncio

from app.models.sprint import Sprint, SprintItem
from app.models.sprint_snapshot import SprintSnapshot
from app.models.work_item import WorkItem
from app.sprint_reports.service import SprintReportService


@pytest_asyncio.fixture
async def sprint(db_session, seed_project):
    today = date.today()
    s = Sprint(
        project_id=seed_project.id,
        name="Service Sprint",
        start_date=today - timedelta(days=3),
        end_date=today + timedelta(days=11),
    )
    db_session.add(s)
    await db_session.flush()
    await db_session.refresh(s)
    return s


@pytest.mark.asyncio
async def test_reports_raise_value_error_for_missing_sprint(db_session):
    svc = SprintReportService(db_session)
    missing = uuid.uuid4()
    with pytest.raises(ValueError, match="迭代不存在"):
        await svc.get_burndown(missing)
    with pytest.raises(ValueError, match="迭代不存在"):
        await svc.get_burnup(missing)
    with pytest.raises(ValueError, match="迭代不存在"):
        await svc.get_cumulative_flow(missing)


@pytest.mark.asyncio
async def test_burndown_and_burnup_use_snapshots(db_session, sprint):
    today = date.today()
    for offset, (total, done) in enumerate([(10, 2), (10, 5)]):
        db_session.add(
            SprintSnapshot(
                sprint_id=sprint.id,
                snapshot_date=today - timedelta(days=2 - offset),
                total_items=total,
                completed_items=done,
                total_points=total,
                completed_points=done,
            )
        )
    await db_session.flush()

    svc = SprintReportService(db_session)
    burndown = await svc.get_burndown(sprint.id)
    assert burndown.total_points == 10
    assert len(burndown.actual_line) == 2
    assert burndown.actual_line[-1]["points"] == 5

    burnup = await svc.get_burnup(sprint.id)
    assert len(burnup.scope_line) == 2
    assert burnup.completed_line[-1]["points"] == 5


@pytest.mark.asyncio
async def test_cumulative_flow_from_snapshots(db_session, sprint):
    db_session.add(
        SprintSnapshot(
            sprint_id=sprint.id,
            snapshot_date=date.today(),
            total_items=10,
            completed_items=4,
            total_points=10,
            completed_points=4,
        )
    )
    await db_session.flush()

    svc = SprintReportService(db_session)
    flow = await svc.get_cumulative_flow(sprint.id)
    assert len(flow.data_points) == 1
    point = flow.data_points[0]
    assert point.done == 4
    assert point.todo + point.in_progress + point.in_review == 6


@pytest.mark.asyncio
async def test_cumulative_flow_from_items_without_snapshots(
    db_session, sprint, seed_project
):
    async def _membership(status):
        # JR-M09: buckets derive from the linked work item status.
        wi = WorkItem(
            title=f"wi-{status}",
            project_id=seed_project.id,
            reporter_id=seed_project.owner_id,
            type="task",
            status=status,
        )
        db_session.add(wi)
        await db_session.flush()
        db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=wi.id))

    for status in ["needs_triage", "in_progress", "done", "weird_status"]:
        await _membership(status)
    await db_session.flush()

    svc = SprintReportService(db_session)
    flow = await svc.get_cumulative_flow(sprint.id)
    assert len(flow.data_points) == 1
    point = flow.data_points[0]
    # unknown status falls back into the todo bucket
    assert point.todo == 2
    assert point.in_progress == 1
    assert point.done == 1
