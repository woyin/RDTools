"""Real-PostgreSQL regressions for two work-item write-path 500s.

Both defects only reproduce on PostgreSQL: SQLite accepts a tz-aware
``sent_at`` silently and enforces unique constraints differently, so these
tests live in the postgres package and need an explicit test database.
"""

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.notification import Notification
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemKeyAlias
from app.work_items import commands
from app.work_items.access import WorkItemPrincipal
from app.work_items.schemas import WorkItemResponse, WorkItemUpdate


async def _seed_project(db: AsyncSession, key: str) -> tuple[User, Project]:
    actor = User(
        username=f"t9-{uuid.uuid4().hex[:8]}",
        email=f"t9-{uuid.uuid4().hex[:8]}@example.test",
        role="admin",
    )
    db.add(actor)
    await db.flush()
    project = Project(
        name=f"T9 {key}",
        key=key,
        owner_id=actor.id,
    )
    db.add(project)
    await db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=actor.id))
    await db.flush()
    return actor, project


@pytest.mark.asyncio
async def test_assigning_an_owner_records_the_notification_sent_time(
    pg_session: AsyncSession,
) -> None:
    """Assigning an owner must not fail on the in-app notification insert."""
    actor, project = await _seed_project(pg_session, key=f"A{uuid.uuid4().hex[:5].upper()}")
    assignee = User(
        username=f"t9-assignee-{uuid.uuid4().hex[:6]}",
        email=f"t9-assignee-{uuid.uuid4().hex[:6]}@example.test",
        role="user",
    )
    pg_session.add(assignee)
    await pg_session.flush()
    pg_session.add(ProjectMember(project_id=project.id, user_id=assignee.id))
    item = WorkItem(
        title="T9 assignment",
        project_id=project.id,
        reporter_id=actor.id,
        status="needs_triage",
    )
    pg_session.add(item)
    await pg_session.flush()

    updated = await commands.update_work_item(
        pg_session,
        WorkItemPrincipal(user=actor),
        item.id,
        WorkItemUpdate(owner_id=assignee.id, expected_revision=item.revision),
    )
    await pg_session.commit()

    assert updated.owner_id == assignee.id
    notification = (
        await pg_session.execute(
            select(Notification).where(Notification.recipient_id == assignee.id)
        )
    ).scalars().first()
    assert notification is not None
    assert notification.status == "sent"
    assert notification.sent_at is not None
    assert notification.sent_at.tzinfo is None


@pytest.mark.asyncio
async def test_project_move_renumbers_in_one_write(pg_session: AsyncSession) -> None:
    """A move may hand out a number that already exists in the old project."""
    actor, source = await _seed_project(pg_session, key=f"S{uuid.uuid4().hex[:5].upper()}")
    target = Project(
        name="T9 target",
        key=f"T{uuid.uuid4().hex[:5].upper()}",
        owner_id=actor.id,
        next_work_item_number=1,
    )
    pg_session.add(target)
    await pg_session.flush()

    mine = WorkItem(
        title="T9 moving",
        project_id=source.id,
        reporter_id=actor.id,
        number=3,
        rank="2",
        status="needs_triage",
    )
    occupying = WorkItem(
        title="T9 existing number one",
        project_id=source.id,
        reporter_id=actor.id,
        number=1,
        rank="0",
        status="needs_triage",
    )
    pg_session.add_all([mine, occupying])
    await pg_session.flush()
    source.next_work_item_number = 4
    await pg_session.flush()

    moved = await commands.update_work_item(
        pg_session,
        WorkItemPrincipal(user=actor),
        mine.id,
        WorkItemUpdate(project_id=target.id, expected_revision=mine.revision),
    )
    await pg_session.commit()

    assert moved.project_id == target.id
    # The target project hands out number 1, which the old project already
    # uses — the write must not collide on (project_id, number).
    assert moved.number == 1
    aliases = (
        await pg_session.execute(
            select(WorkItemKeyAlias).where(WorkItemKeyAlias.work_item_id == mine.id)
        )
    ).scalars().all()
    assert [alias.key for alias in aliases] == [f"{source.key}-3"]
    assert (await pg_session.get(WorkItem, occupying.id)).number == 1
    # The endpoint serializes the same ORM object; expired attributes would
    # surface here instead of in the HTTP layer.
    response = WorkItemResponse.model_validate(moved)
    assert response.number == 1
    assert response.project_id == target.id
    # The move is one logical modification: one revision bump, one audit row
    # naming only project_id (number is implied by the re-key).
    assert moved.revision == 2
    audits = (
        await pg_session.execute(
            select(AuditLog).where(AuditLog.entity_id == str(mine.id))
        )
    ).scalars().all()
    assert len(audits) == 1
    assert json.loads(audits[0].changes)["changed_fields"] == ["project_id"]
