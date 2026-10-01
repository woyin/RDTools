"""Governance events must record executor type."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.lean_kanban import service as kanban_service
from app.models.lean_kanban import KanbanBoard, KanbanCardMove
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_move_card_records_agent_actor(db_session: AsyncSession, seed_project):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:6]}",
        email=f"{uuid.uuid4().hex[:8]}@agents.rdtools.local",
        user_kind=UserKind.agent.value,
        agent_name="claude-code",
    )
    db_session.add(agent)
    board = KanbanBoard(project_id=seed_project.id, name="b")
    work_item = WorkItem(
        title="Card", project_id=seed_project.id, status="needs_validation"
    )
    db_session.add_all([board, work_item])
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=agent.id, role="member")
    )
    await db_session.flush()

    await kanban_service.move_card(db_session, agent, board.id, work_item.id, "done")

    move = (
        (await db_session.execute(select(KanbanCardMove))).scalars().one()
    )
    assert move.actor_type == "agent"
    assert str(move.moved_by_id) == str(agent.id)


@pytest.mark.asyncio
async def test_audit_action_accepts_actor_type(db_session: AsyncSession):
    entry = await AuditService.log_action(
        db_session,
        user_id=None,
        action="probe.system",
        entity_type="sprint",
        actor_type="system",
    )
    assert entry.actor_type == "system"


@pytest.mark.asyncio
async def test_audit_action_defaults_to_human(db_session: AsyncSession):
    entry = await AuditService.log_action(
        db_session, user_id=None, action="probe.default", entity_type="sprint"
    )
    assert entry.actor_type == "human"


@pytest.mark.asyncio
async def test_status_transition_attributes_agent_actor(db_session: AsyncSession, seed_project):
    """An agent-driven transition records agent attribution and entrypoint."""
    import json
    import uuid as _uuid

    from app.models.audit_log import AuditLog
    from app.models.team import ProjectMember
    from app.models.user import User, UserKind
    from app.models.work_item import WorkItem
    from app.work_items.status import change_work_item_status

    agent = User(
        username=f"agent-{_uuid.uuid4().hex[:8]}",
        email=f"{_uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()
    db_session.add(
        ProjectMember(project_id=seed_project.id, user_id=agent.id, role="member")
    )
    item = WorkItem(
        title=f"Agent move {_uuid.uuid4().hex[:6]}",
        project_id=seed_project.id,
        reporter_id=agent.id,
    )
    db_session.add(item)
    await db_session.flush()

    await change_work_item_status(
        db_session,
        agent,
        item.id,
        "needs_review",
        entrypoint="agent",
    )

    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.status_change",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalar_one()
    assert entry.actor_type == "agent"
    assert str(entry.user_id) == str(agent.id)
    payload = json.loads(entry.changes)
    assert payload["entrypoint"] == "agent"
