"""Public project workload behavior for JR-PM02."""

from datetime import date
import uuid

import httpx
import pytest

from app.models.sprint import Sprint, SprintItem
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance),
        base_url="http://testserver",
    )


@pytest.mark.asyncio
async def test_workload_spreads_remaining_hours_and_applies_member_capacity_share(
    db_session, app_client, seed_project, seed_user
):
    """Known planned hours and capacity use the same selected working days."""
    unavailable_date = date(2026, 9, 29)
    db_session.add(
        WorkItem(
            title="Three day task",
            project_id=seed_project.id,
            owner_id=seed_user.id,
            status="in_progress",
            start_date=date(2026, 9, 28),
            due_date=date(2026, 9, 30),
            remaining_estimate=12,
            story_points=5,
        )
    )
    await db_session.flush()

    async with await _client(app_client) as client:
        capacity = await client.put(
            f"/api/v1/sprints/projects/{seed_project.id}/capacities",
            json={
                "user_id": str(seed_user.id),
                "available_hours_per_day": 8,
                "capacity_share": 0.5,
                "unavailable_dates": [unavailable_date.isoformat()],
            },
        )
        assert capacity.status_code == 200, capacity.text

        response = await client.get(
            f"/api/v1/projects/{seed_project.id}/workload",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-09-29",
                "as_of": "2026-09-27",
            },
        )

    assert response.status_code == 200, response.text
    workload = response.json()
    member = next(row for row in workload["members"] if row["user_id"] == str(seed_user.id))
    assert member["planned_hours"] == 6
    assert member["capacity_hours"] == 4
    assert member["story_points"] == 5
    assert member["overloaded"] is True


@pytest.mark.asyncio
async def test_workload_keeps_missing_estimate_and_unplanned_work_visible_as_unknown(
    db_session, app_client, seed_project, seed_user
):
    db_session.add_all(
        [
            WorkItem(
                title="Unknown estimate",
                project_id=seed_project.id,
                owner_id=seed_user.id,
                status="in_progress",
                start_date=date(2026, 9, 28),
                due_date=date(2026, 9, 30),
            ),
            WorkItem(
                title="Unplanned with an estimate",
                project_id=seed_project.id,
                owner_id=seed_user.id,
                status="in_progress",
                remaining_estimate=4,
            ),
        ]
    )
    await db_session.flush()

    async with await _client(app_client) as client:
        response = await client.get(
            f"/api/v1/projects/{seed_project.id}/workload",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-09-30",
                "as_of": "2026-09-27",
            },
        )

    assert response.status_code == 200, response.text
    member = next(
        row for row in response.json()["members"] if row["user_id"] == str(seed_user.id)
    )
    assert member["capacity_hours"] is None
    assert member["planned_hours"] == 0
    assert member["unknown_estimate_count"] == 1
    assert member["unplanned_work_item_count"] == 1
    assert member["load_complete"] is False
    assert member["overloaded"] is None


@pytest.mark.asyncio
async def test_sprint_executor_capacity_is_separate_from_work_item_owner(
    db_session, app_client, seed_project, seed_user
):
    executor = User(
        username=f"executor-{uuid.uuid4().hex[:8]}",
        email=f"executor-{uuid.uuid4().hex[:8]}@example.test",
    )
    reviewer = User(
        username=f"reviewer-{uuid.uuid4().hex[:8]}",
        email=f"reviewer-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add_all([executor, reviewer])
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=executor.id, role="member")
    )
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=reviewer.id, role="member")
    )
    item = WorkItem(
        title="Assigned execution",
        project_id=seed_project.id,
        owner_id=seed_user.id,
        status="in_progress",
        start_date=date(2026, 9, 28),
        due_date=date(2026, 9, 29),
        remaining_estimate=8,
        story_points=3,
    )
    sprint = Sprint(
        project_id=seed_project.id,
        name="Capacity sprint",
        status="active",
        start_date=date(2026, 9, 28),
        end_date=date(2026, 9, 29),
    )
    db_session.add_all([item, sprint])
    await db_session.flush()
    sprint_item = SprintItem(
        sprint_id=sprint.id,
        work_item_id=item.id,
        assignee_id=executor.id,
        reviewer_id=reviewer.id,
    )
    db_session.add(sprint_item)
    await db_session.flush()

    async with await _client(app_client) as client:
        update = await client.put(
            f"/api/v1/sprints/{sprint.id}/items/{sprint_item.id}",
            json={"assignee_id": str(executor.id)},
        )
        assert update.status_code == 200, update.text
        response = await client.get(
            f"/api/v1/projects/{seed_project.id}/workload",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-09-29",
                "as_of": "2026-09-27",
            },
        )

    assert response.status_code == 200, response.text
    rows = {row["user_id"]: row for row in response.json()["members"]}
    assert rows[str(seed_user.id)]["planned_hours"] == 0
    assert rows[str(executor.id)]["planned_hours"] == 8
    assert rows[str(executor.id)]["story_points"] == 3
    assert rows[str(reviewer.id)]["planned_hours"] == 0
    assert rows[str(reviewer.id)]["review_slots_used"] == 1
    assert update.json()["work_item_owner_id"] == str(seed_user.id)


@pytest.mark.asyncio
async def test_sprint_executor_must_be_active_project_member_or_project_owner(
    db_session, app_client, seed_project, seed_user
):
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"outsider-{uuid.uuid4().hex[:8]}@example.test",
    )
    inactive = User(
        username=f"inactive-{uuid.uuid4().hex[:8]}",
        email=f"inactive-{uuid.uuid4().hex[:8]}@example.test",
        is_active=False,
    )
    db_session.add_all([outsider, inactive])
    item = WorkItem(title="Assignment target", project_id=seed_project.id)
    sprint = Sprint(
        project_id=seed_project.id,
        name="Assignment validation",
        status="planning",
        start_date=date(2026, 9, 28),
        end_date=date(2026, 10, 2),
    )
    db_session.add_all([item, sprint])
    await db_session.flush()
    sprint_item = SprintItem(sprint_id=sprint.id, work_item_id=item.id)
    db_session.add(sprint_item)
    await db_session.flush()

    async with await _client(app_client) as client:
        outsider_update = await client.put(
            f"/api/v1/sprints/{sprint.id}/items/{sprint_item.id}",
            json={"assignee_id": str(outsider.id)},
        )
        inactive_update = await client.put(
            f"/api/v1/sprints/{sprint.id}/items/{sprint_item.id}",
            json={"assignee_id": str(inactive.id)},
        )

    assert outsider_update.status_code == 422
    assert inactive_update.status_code == 422


@pytest.mark.asyncio
async def test_working_days_and_capacity_share_are_validated_and_recomputed(
    app_client, seed_project, seed_user
):
    async with await _client(app_client) as client:
        invalid_days = await client.put(
            f"/api/v1/projects/{seed_project.id}",
            json={"working_days": [0, 0]},
        )
        calendar = await client.put(
            f"/api/v1/projects/{seed_project.id}",
            json={"working_days": [4, 0, 2]},
        )
        invalid_share = await client.put(
            f"/api/v1/sprints/projects/{seed_project.id}/capacities",
            json={
                "user_id": str(seed_user.id),
                "available_hours_per_day": 8,
                "capacity_share": 1.1,
            },
        )
        capacity = await client.put(
            f"/api/v1/sprints/projects/{seed_project.id}/capacities",
            json={
                "user_id": str(seed_user.id),
                "available_hours_per_day": 8,
                "capacity_share": 1,
            },
        )
        workload = await client.get(
            f"/api/v1/projects/{seed_project.id}/workload",
            params={
                "date_from": "2026-09-28",
                "date_to": "2026-10-04",
                "as_of": "2026-09-27",
            },
        )

    assert invalid_days.status_code == 422
    assert calendar.status_code == 200
    assert calendar.json()["working_days"] == [0, 2, 4]
    assert invalid_share.status_code == 422
    assert capacity.status_code == 200
    row = next(
        item for item in workload.json()["members"] if item["user_id"] == str(seed_user.id)
    )
    assert row["capacity_hours"] == 24
    assert row["overloaded"] is False
