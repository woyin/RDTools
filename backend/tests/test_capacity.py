"""Tests for T04: separate modeling and enforcement of human vs agent capacity."""

import httpx
import pytest

from app.core.deps import get_current_user
from app.main import app
from app.models.team import ProjectMember
from app.models.user import User, UserKind


async def _client(app_instance):
    transport = httpx.ASGITransport(app=app_instance)
    return httpx.AsyncClient(transport=transport, base_url="http://testserver")


@pytest.mark.asyncio
async def test_human_capacity_configuration(db_session, app_client, seed_project, seed_user):
    """T04: Configure human capacity: hours and review slots."""
    pid = str(seed_project.id)
    uid = str(seed_user.id)

    async with await _client(app_client) as c:
        # 1. Valid human capacity
        res = await c.put(f"/api/v1/sprints/projects/{pid}/capacities", json={
            "user_id": uid,
            "capacity_kind": "human",
            "available_hours_per_day": 7.5,
            "max_review_slots": 3,
        })
        assert res.status_code == 200
        data = res.json()
        assert data["user_id"] == uid
        assert data["available_hours_per_day"] == 7.5
        assert data["max_review_slots"] == 3
        assert data["revision"] == 1

        # 2. Query back
        get_res = await c.get(f"/api/v1/sprints/projects/{pid}/capacities")
        assert get_res.status_code == 200
        items = get_res.json()
        assert len(items) == 1
        assert items[0]["user_id"] == uid


@pytest.mark.asyncio
async def test_human_cannot_have_agent_token_budget(db_session, app_client, seed_project, seed_user):
    """T04: Humans cannot be configured with agent token budgets or concurrency."""
    pid = str(seed_project.id)
    uid = str(seed_user.id)

    async with await _client(app_client) as c:
        res = await c.put(f"/api/v1/sprints/projects/{pid}/capacities", json={
            "user_id": uid,
            "capacity_kind": "human",
            "token_budget": 50000,
        })
        assert res.status_code == 422
        assert "Token 预算" in res.json()["detail"]


@pytest.mark.asyncio
async def test_agent_capacity_configuration(db_session, app_client, seed_project):
    """T04: Configure agent capacity: concurrency, token and timeout limits."""
    pid = str(seed_project.id)

    agent = User(
        username="coding-agent-bot",
        email="agent@example.test",
        user_kind=UserKind.agent.value,
        is_active=True,
    )
    db_session.add(agent)
    await db_session.flush()

    db_session.add(ProjectMember(project_id=seed_project.id, user_id=agent.id, role="developer"))
    await db_session.flush()

    async with await _client(app_client) as c:
        # 1. Valid agent capacity
        res = await c.put(f"/api/v1/sprints/projects/{pid}/capacities", json={
            "user_id": str(agent.id),
            "capacity_kind": "agent",
            "max_concurrency": 4,
            "token_budget": 200000,
            "timeout_seconds_budget": 3600,
        })
        assert res.status_code == 200
        data = res.json()
        assert data["max_concurrency"] == 4
        assert data["token_budget"] == 200000

        # 2. Agent cannot have human work hours
        invalid_res = await c.put(f"/api/v1/sprints/projects/{pid}/capacities", json={
            "user_id": str(agent.id),
            "capacity_kind": "agent",
            "available_hours_per_day": 8.0,
        })
        assert invalid_res.status_code == 422
        assert "工时" in invalid_res.json()["detail"]


@pytest.mark.asyncio
async def test_cross_project_or_non_member_rejected(db_session, app_client, seed_project):
    """T04: Users who are not project members cannot have capacity configured."""
    pid = str(seed_project.id)
    stranger = User(username="stranger-user", email="stranger@example.test", is_active=True)
    db_session.add(stranger)
    await db_session.flush()

    async with await _client(app_client) as c:
        res = await c.put(f"/api/v1/sprints/projects/{pid}/capacities", json={
            "user_id": str(stranger.id),
            "available_hours_per_day": 6.0,
        })
        assert res.status_code == 422
        assert "不是该项目的成员" in res.json()["detail"]


@pytest.mark.asyncio
async def test_capacity_updates_reject_stale_revision(
    db_session, app_client, seed_project, seed_user
):
    url = f"/api/v1/sprints/projects/{seed_project.id}/capacities"
    async with await _client(app_client) as client:
        created = await client.put(
            url,
            json={"user_id": str(seed_user.id), "available_hours_per_day": 6},
        )
        assert created.status_code == 200, created.text
        assert created.json()["revision"] == 1

        updated = await client.put(
            url,
            json={
                "user_id": str(seed_user.id),
                "available_hours_per_day": 7,
                "expected_revision": created.json()["revision"],
            },
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["revision"] == 2

        stale = await client.put(
            url,
            json={
                "user_id": str(seed_user.id),
                "available_hours_per_day": 8,
                "expected_revision": created.json()["revision"],
            },
        )
        assert stale.status_code == 409, stale.text

        current = await client.get(url)

    assert current.status_code == 200, current.text
    assert current.json()[0]["available_hours_per_day"] == 7
    assert current.json()[0]["revision"] == 2


@pytest.mark.asyncio
async def test_project_share_and_unavailable_dates_cannot_be_sprint_scoped(
    db_session, app_client, seed_project, seed_user
):
    from app.models.sprint import Sprint

    sprint = Sprint(
        project_id=seed_project.id,
        name="Capacity scope",
        status="planning",
        start_date=None,
        end_date=None,
    )
    db_session.add(sprint)
    await db_session.flush()

    async with await _client(app_client) as client:
        response = await client.put(
            f"/api/v1/sprints/projects/{seed_project.id}/capacities",
            json={
                "user_id": str(seed_user.id),
                "sprint_id": str(sprint.id),
                "capacity_share": 0.5,
                "unavailable_dates": ["2026-10-02"],
            },
        )

    assert response.status_code == 422, response.text
    assert "项目级容量" in response.json()["detail"]


@pytest.mark.asyncio
async def test_project_member_can_edit_capacity_and_viewer_is_read_only(
    db_session, app_client, seed_project
):
    member = User(
        username="capacity-member",
        email="capacity-member@example.test",
        user_kind=UserKind.human.value,
    )
    viewer = User(
        username="capacity-viewer",
        email="capacity-viewer@example.test",
        user_kind=UserKind.human.value,
    )
    db_session.add_all([member, viewer])
    await db_session.flush()
    db_session.add_all([
        ProjectMember(project_id=seed_project.id, user_id=member.id, role="member"),
        ProjectMember(project_id=seed_project.id, user_id=viewer.id, role="viewer"),
    ])
    await db_session.flush()
    url = f"/api/v1/sprints/projects/{seed_project.id}/capacities"
    default_current_user = app.dependency_overrides[get_current_user]

    async def current_member():
        return member

    app.dependency_overrides[get_current_user] = current_member
    async with await _client(app_client) as client:
        member_write = await client.put(
            url,
            json={"user_id": str(member.id), "available_hours_per_day": 6, "capacity_share": 0.5},
        )
    app.dependency_overrides[get_current_user] = default_current_user

    async def current_viewer():
        return viewer

    app.dependency_overrides[get_current_user] = current_viewer
    async with await _client(app_client) as client:
        viewer_read = await client.get(url)
        viewer_write = await client.put(
            url,
            json={"user_id": str(viewer.id), "available_hours_per_day": 6},
        )
    app.dependency_overrides[get_current_user] = default_current_user

    assert member_write.status_code == 200, member_write.text
    assert viewer_read.status_code == 200, viewer_read.text
    assert viewer_write.status_code == 403, viewer_write.text
