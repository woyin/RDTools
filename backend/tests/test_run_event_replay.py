"""Authorized cursor replay of run event streams (R15)."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.events_stream import append_run_event
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.coding_agent_run import CodingAgentRun
from app.models.project import Project
from app.models.user import User


async def _seed_run(db: AsyncSession, owner: User, project: Project | None = None) -> uuid.UUID:
    run = AgentRun(
        project_id=project.id if project else None,
        user_id=owner.id,
        goal="replay target",
        status=AgentRunStatus.running.value,
    )
    db.add(run)
    await db.flush()
    return run.id


async def _client(app_instance):
    return AsyncClient(
        transport=ASGITransport(app=app_instance), base_url="http://testserver"
    )


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_replay_requires_run_visibility(db_session, app_client, seed_user):
    """跨项目订阅被拒绝：非成员不能重放他人运行的事件。"""
    stranger = User(
        username=f"rp-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"RP-{uuid.uuid4().hex[:6]}",
        key=f"RP{uuid.uuid4().hex[:5].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.commit()

    # Enqueue events directly for a synthetic run id (events are not FK-bound).
    run_id = uuid.uuid4()
    await append_run_event(db_session, run_id=run_id, type="step", payload={"i": 1})
    await db_session.commit()

    run_id = await _seed_run(db_session, stranger, project)
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/events/runs/{run_id}/replay")
    assert r.status_code == 403


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_replay_returns_stable_ids_and_cursor(db_session, app_client, seed_user):
    run_id = await _seed_run(db_session, seed_user)
    for index in range(4):
        await append_run_event(
            db_session, run_id=run_id, type="step", payload={"index": index}
        )
    await db_session.commit()

    async with await _client(app_client) as c:
        page1 = await c.get(f"/api/v1/events/runs/{run_id}/replay", params={"limit": 2})
        assert page1.status_code == 200
        body = page1.json()
        assert [e["seq"] for e in body["events"]] == [1, 2]
        assert body["last_seq"] == 2
        assert body["has_more"] is True
        # Stable event IDs equal seq for dedupe.
        assert body["events"][0]["id"] == 1

        page2 = await c.get(
            f"/api/v1/events/runs/{run_id}/replay",
            params={"after_seq": body["last_seq"]},
        )
        body2 = page2.json()
        assert [e["seq"] for e in body2["events"]] == [3, 4]
        assert body2["has_more"] is False

        # Replaying page1 again yields identical events (dedupe by seq).
        page1_again = await c.get(
            f"/api/v1/events/runs/{run_id}/replay", params={"limit": 2}
        )
        assert [e["seq"] for e in page1_again.json()["events"]] == [1, 2]


@pytest.mark.asyncio
async def test_replay_unknown_run_is_404(db_session, app_client, seed_user):
    async with await _client(app_client) as c:
        r = await c.get(f"/api/v1/events/runs/{uuid.uuid4()}/replay")
    assert r.status_code == 404


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_replay_supports_owned_coding_agent_run(db_session, app_client, seed_user, seed_project):
    run = CodingAgentRun(
        project_id=seed_project.id,
        user_id=seed_user.id,
        agent_name="mock",
        prompt="replay ACP events",
        workspace_path="/tmp/replay-workspace",
        status="completed",
    )
    db_session.add(run)
    await db_session.flush()
    await append_run_event(
        db_session, run_id=run.id, type="done", payload={"status": "completed"},
    )
    await db_session.commit()

    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/events/runs/{run.id}/replay")
    assert response.status_code == 200
    assert [event["type"] for event in response.json()["events"]] == ["done"]


@pytest.mark.asyncio
@pytest.mark.ai_native_event
async def test_replay_denies_unrelated_coding_agent_project(
    db_session, app_client, seed_user,
):
    owner = User(
        username=f"coding-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name=f"Coding-{uuid.uuid4().hex[:6]}",
        key=f"C{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    run = CodingAgentRun(
        project_id=project.id,
        user_id=owner.id,
        agent_name="mock",
        prompt="private coding task",
        workspace_path="/tmp/private-coding-workspace",
        status="completed",
    )
    db_session.add(run)
    await db_session.commit()

    async with await _client(app_client) as c:
        response = await c.get(f"/api/v1/events/runs/{run.id}/replay")
    assert response.status_code == 403
