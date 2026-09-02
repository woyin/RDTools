"""Actor foundation model tests: user kinds, run linkage, actor typing, ledger."""
import uuid

import httpx

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User, UserKind


@pytest.mark.asyncio
async def test_user_kind_defaults_to_human(db_session: AsyncSession):
    user = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(user)
    await db_session.flush()

    assert user.user_kind == UserKind.human.value
    assert user.agent_name is None
    assert user.actor_type == "human"


@pytest.mark.asyncio
async def test_agent_user_row_has_agent_actor_type(db_session: AsyncSession):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    await db_session.flush()

    assert agent.user_kind == UserKind.agent.value
    assert agent.agent_name == "claude-code"
    assert agent.actor_type == "agent"


@pytest.mark.asyncio
async def test_agent_run_links_to_work_item(db_session: AsyncSession, seed_project):
    from app.models.coding_agent_run import CodingAgentRun
    from app.models.work_item import WorkItem

    work_item = WorkItem(title="Linked item", project_id=seed_project.id)
    db_session.add(work_item)
    await db_session.flush()

    run = CodingAgentRun(
        project_id=seed_project.id,
        user_id=seed_project.owner_id,
        agent_name="claude-code",
        prompt="fix bug",
        workspace_path="/tmp/ws",
        work_item_id=work_item.id,
    )
    db_session.add(run)
    await db_session.flush()

    assert run.work_item_id == work_item.id


@pytest.mark.asyncio
async def test_card_move_and_audit_default_actor_type(db_session: AsyncSession, seed_user):
    from app.models.audit_log import AuditLog
    from app.models.lean_kanban import KanbanCardMove

    move = KanbanCardMove(
        board_id=uuid.uuid4(),
        work_item_id=uuid.uuid4(),
        to_column="done",
        moved_by_id=seed_user.id,
    )
    entry = AuditLog(action="probe", entity_type="work_item")
    db_session.add_all([move, entry])
    await db_session.flush()

    assert move.actor_type == "human"
    assert entry.actor_type == "human"


@pytest.mark.asyncio
async def test_ai_decision_event_roundtrip(db_session: AsyncSession, seed_user):
    from app.models.ai_decision import AIDecisionEvent, AIDecisionType

    event = AIDecisionEvent(
        subject_type="schedule_suggestion",
        subject_id=uuid.uuid4(),
        decision=AIDecisionType.accepted.value,
        user_id=seed_user.id,
    )
    db_session.add(event)
    await db_session.flush()

    assert event.decision == "accepted"
    assert event.decided_at is not None


@pytest.mark.asyncio
async def test_project_overview_counts_only_human_members(
    db_session, app_client, seed_project, seed_user
):
    from app.models.team import ProjectMember

    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=seed_user.id))
    await db_session.flush()
    db_session.add(ProjectMember(project_id=seed_project.id, user_id=agent.id))
    await db_session.flush()

    transport = httpx.ASGITransport(app=app_client)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        r = await c.get(f"/api/v1/projects/{seed_project.id}/overview")
    assert r.status_code == 200
    assert r.json()["member_count"] == 1  # 只算 seed_user，agent 不计
