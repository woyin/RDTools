"""JR-PM01: time logs obey work-item visibility and value boundaries."""

from __future__ import annotations

import uuid
from datetime import date

import httpx
import pytest
from sqlalchemy import delete

from app.core.deps import get_current_user
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem


async def _client(app_instance):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_instance),
        base_url="http://testserver",
    )


async def _time_log(client: httpx.AsyncClient, work_item_id: str) -> dict:
    response = await client.post(
        "/api/v1/time-logs/",
        json={
            "work_item_id": work_item_id,
            "hours": 1.5,
            "logged_date": "2026-09-30",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_time_log_list_and_summary_require_item_visibility(
    db_session, app_client, seed_project, seed_user
):
    item = WorkItem(
        title="Private work", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(item)
    await db_session.flush()
    async with await _client(app_client) as owner:
        log = await _time_log(owner, str(item.id))
        scoped = await owner.get(
            "/api/v1/time-logs/",
            params={
                "project_id": str(seed_project.id),
                "user_id": str(seed_user.id),
                "date_from": "2026-09-30",
                "date_to": "2026-09-30",
                "limit": 10,
            },
        )
        assert scoped.status_code == 200
        assert [entry["id"] for entry in scoped.json()] == [log["id"]]

    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"outsider-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: outsider

    async with await _client(app_client) as client:
        response = await client.get("/api/v1/time-logs/")
        assert response.status_code == 200
        assert log["id"] not in {entry["id"] for entry in response.json()}

        response = await client.get(
            "/api/v1/time-logs/", params={"work_item_id": str(item.id)}
        )
        assert response.status_code == 403

        response = await client.get(
            "/api/v1/time-logs/summary", params={"work_item_id": str(item.id)}
        )
        assert response.status_code == 403


@pytest.mark.asyncio
async def test_revoked_member_cannot_update_or_delete_own_time_log(
    db_session, app_client, seed_project, seed_user
):
    member = User(
        username=f"member-{uuid.uuid4().hex[:8]}",
        email=f"member-{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(member)
    await db_session.flush()
    db_session.add(
        ProjectMember(
            project_id=seed_project.id,
            user_id=member.id,
            role=MemberRole.member.value,
        )
    )
    item = WorkItem(
        title="Shared work", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(item)
    await db_session.flush()
    app_client.dependency_overrides[get_current_user] = lambda: member

    async with await _client(app_client) as client:
        log = await _time_log(client, str(item.id))
        edited = await client.put(
            f"/api/v1/time-logs/{log['id']}", json={"hours": 2.0}
        )
        assert edited.status_code == 200
        assert edited.json()["hours"] == 2.0
        revoked_log = await _time_log(client, str(item.id))

    await db_session.execute(
        delete(ProjectMember).where(
            ProjectMember.project_id == seed_project.id,
            ProjectMember.user_id == member.id,
        )
    )
    from app.core.permissions import invalidate_permission_cache

    invalidate_permission_cache(db_session)
    app_client.dependency_overrides[get_current_user] = lambda: member

    async with await _client(app_client) as client:
        update = await client.put(
            f"/api/v1/time-logs/{log['id']}", json={"hours": 3.0}
        )
        remove = await client.delete(f"/api/v1/time-logs/{revoked_log['id']}")
        assert update.status_code == 403
        assert remove.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("hours", ["0", "-1", "NaN", "Infinity"])
async def test_time_log_rejects_non_positive_or_non_finite_hours(
    db_session, app_client, seed_project, seed_user, hours
):
    item = WorkItem(
        title="Estimate task", project_id=seed_project.id, reporter_id=seed_user.id
    )
    db_session.add(item)
    await db_session.flush()
    async with await _client(app_client) as client:
        response = await client.post(
            "/api/v1/time-logs/",
            content=(
                '{"work_item_id":"%s","hours":%s,"logged_date":"2026-09-30"}'
                % (item.id, hours)
            ),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 422


@pytest.mark.asyncio
async def test_work_item_estimates_reject_negative_and_non_finite_values(
    db_session, app_client, seed_project
):
    async with await _client(app_client) as client:
        for payload in (
            '{"title":"Negative","project_id":"%s","original_estimate":-1}'
            % seed_project.id,
            '{"title":"Infinite","project_id":"%s","remaining_estimate":Infinity}'
            % seed_project.id,
        ):
            response = await client.post(
                "/api/v1/work-items/",
                content=payload,
                headers={"content-type": "application/json"},
            )
            assert response.status_code == 422


@pytest.mark.asyncio
async def test_time_log_update_and_work_item_date_range_validation(
    db_session, app_client, seed_project, seed_user
):
    item = WorkItem(
        title="Date range task",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        start_date=date(2026, 9, 10),
        due_date=date(2026, 9, 20),
    )
    db_session.add(item)
    await db_session.flush()
    async with await _client(app_client) as client:
        log = await _time_log(client, str(item.id))
        for hours in (0, -0.5):
            response = await client.put(
                f"/api/v1/time-logs/{log['id']}", json={"hours": hours}
            )
            assert response.status_code == 422

        response = await client.put(
            f"/api/v1/work-items/{item.id}",
            json={"start_date": "2026-09-25", "expected_revision": 1},
        )
        assert response.status_code == 422

        response = await client.post(
            "/api/v1/work-items/",
            json={
                "title": "Invalid date range",
                "project_id": str(seed_project.id),
                "start_date": "2026-09-25",
                "due_date": "2026-09-20",
            },
        )
        assert response.status_code == 422
