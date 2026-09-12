"""Real-PostgreSQL audit atomicity checks (A09).

Audit entries must live in the same transaction as the business write: a
rejected batch leaves zero audit rows, a committed batch's summary audit is
visible from an independent connection.
"""

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit_logs.service import AuditService
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.status import (
    BatchStatusTransitionRejected,
    change_work_items_status,
)


async def _make_batch(
    db: AsyncSession, count: int, *, first_status: str = "done"
) -> tuple[User, list[WorkItem]]:
    owner = User(
        username=f"pg-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"PG-{uuid.uuid4().hex[:6]}",
        key=f"G{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()  # populate project.id before referencing it
    db.add(ProjectMember(project_id=project.id, user_id=owner.id))
    items = []
    for index in range(count):
        status = first_status if index == 0 else "needs_triage"
        item = WorkItem(
            title=f"PG audit {uuid.uuid4().hex[:6]}-{index}",
            project_id=project.id,
            reporter_id=owner.id,
            status=status,
        )
        db.add(item)
        items.append(item)
    await db.flush()
    return owner, items


async def _audit_count(session) -> int:
    rows = await session.execute(select(AuditLog).where(AuditLog.user_id.is_not(None)))
    return len(rows.scalars().all())


@pytest.mark.asyncio
async def test_rolled_back_batch_leaves_no_audit(pg_session, pg_session_factory):
    owner, items = await _make_batch(pg_session, 3)
    await pg_session.commit()

    # A prior mutation committed its audit; the failed batch must add none.
    await AuditService.log_work_item_mutation(
        pg_session,
        user_id=owner.id,
        action="work_item.update",
        entity_id=str(items[0].id),
        entrypoint="http",
        actor_type=owner.actor_type,
    )
    await pg_session.commit()
    async with pg_session_factory() as counter:
        baseline = await _audit_count(counter)
    assert baseline == 1

    with pytest.raises(BatchStatusTransitionRejected):
        await change_work_items_status(
            pg_session, owner, [item.id for item in items], "in_progress"
        )
    await pg_session.commit()

    async with pg_session_factory() as verifier:
        assert await _audit_count(verifier) == baseline
        entries = (
            await verifier.execute(
                select(AuditLog).where(AuditLog.action == "work_item.bulk_status_change")
            )
        ).scalars().all()
        assert entries == []


@pytest.mark.asyncio
async def test_committed_batch_audit_visible_to_other_connection(
    pg_session, pg_session_factory
):
    owner, items = await _make_batch(pg_session, 2, first_status="needs_triage")
    await pg_session.commit()

    await change_work_items_status(
        pg_session,
        owner,
        [item.id for item in items],
        "needs_review",
    )
    await pg_session.commit()

    async with pg_session_factory() as verifier:
        entries = (
            await verifier.execute(
                select(AuditLog).where(
                    AuditLog.action == "work_item.bulk_status_change"
                )
            )
        ).scalars().all()
        assert len(entries) == 1
        payload = json.loads(entries[0].changes)
        assert payload["item_count"] == 2
        assert payload["to_status"] == "needs_review"
