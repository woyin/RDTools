"""Governance events must record executor type."""
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.lean_kanban import service as kanban_service
from app.models.lean_kanban import KanbanBoard, KanbanCardMove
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
    work_item = WorkItem(title="Card", project_id=seed_project.id)
    db_session.add_all([board, work_item])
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
