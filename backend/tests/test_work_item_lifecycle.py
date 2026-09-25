"""Zero-touch lifecycle engine tests (W10, R24)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.lifecycle_engine import (
    LifecycleEvent,
    LifecycleOutcome,
    handle_lifecycle_event,
)


async def _make_item(
    db_session: AsyncSession, seed_user, seed_project, status: str
) -> WorkItem:
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        owner_id=seed_user.id,
        title=f"lifecycle-{uuid.uuid4().hex[:6]}",
        status=status,
    )
    db_session.add(item)
    await db_session.commit()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_agent_start_moves_ready_item_to_in_progress(
    db_session, seed_user, seed_project
):
    item = await _make_item(db_session, seed_user, seed_project,
                            WorkItemStatus.ready_for_planning.value)
    outcome = await handle_lifecycle_event(
        db_session, LifecycleEvent.agent_run_started, item.id, actor=seed_user
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert outcome.transitioned is True
    assert outcome.from_status == WorkItemStatus.ready_for_planning.value
    assert outcome.to_status == WorkItemStatus.in_progress.value
    assert item.status == WorkItemStatus.in_progress.value


@pytest.mark.asyncio
async def test_evidence_then_ci_moves_item_to_done_without_human_touch(
    db_session, seed_user, seed_project
):
    """Full zero-touch chain: in_progress -> evidence -> CI verified -> done."""
    item = await _make_item(db_session, seed_user, seed_project,
                            WorkItemStatus.in_progress.value)
    first = await handle_lifecycle_event(
        db_session, LifecycleEvent.evidence_emitted, item.id, actor=seed_user
    )
    await db_session.commit()
    assert first.transitioned is True
    assert first.to_status == WorkItemStatus.needs_validation.value

    second = await handle_lifecycle_event(
        db_session, LifecycleEvent.ci_verified, item.id, actor=seed_user
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert second.transitioned is True
    assert second.to_status == WorkItemStatus.done.value
    assert item.status == WorkItemStatus.done.value
    assert item.revision >= 2


@pytest.mark.asyncio
async def test_repeated_event_is_idempotent(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project,
                            WorkItemStatus.in_progress.value)
    first = await handle_lifecycle_event(
        db_session, LifecycleEvent.evidence_emitted, item.id, actor=seed_user
    )
    await db_session.commit()
    # Same event again: target status equals current, so it is a no-op.
    second = await handle_lifecycle_event(
        db_session, LifecycleEvent.evidence_emitted, item.id, actor=seed_user
    )
    await db_session.commit()
    assert first.transitioned is True
    assert second.transitioned is False
    assert second.reason == "no_transition_for_status"


@pytest.mark.asyncio
async def test_revision_conflict_never_overwrites(db_session, seed_user, seed_project):
    """A concurrent change (stale expected revision) is skipped, not forced."""
    item = await _make_item(db_session, seed_user, seed_project,
                            WorkItemStatus.in_progress.value)
    outcome = await handle_lifecycle_event(
        db_session,
        LifecycleEvent.evidence_emitted,
        item.id,
        actor=seed_user,
        expected_revision=item.revision + 999,
    )
    await db_session.commit()
    await db_session.refresh(item)
    assert outcome.transitioned is False
    assert outcome.reason == "revision_conflict"
    assert item.status == WorkItemStatus.in_progress.value


@pytest.mark.asyncio
async def test_unknown_item_reports_not_found(db_session, seed_user):
    outcome = await handle_lifecycle_event(
        db_session,
        LifecycleEvent.ci_verified,
        uuid.uuid4(),
        actor=seed_user,
    )
    assert isinstance(outcome, LifecycleOutcome)
    assert outcome.transitioned is False
    assert outcome.reason == "work_item_not_found"


@pytest.mark.asyncio
async def test_event_on_closed_item_is_noop(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project,
                            WorkItemStatus.closed.value)
    outcome = await handle_lifecycle_event(
        db_session, LifecycleEvent.ci_verified, item.id, actor=seed_user
    )
    await db_session.commit()
    assert outcome.transitioned is False
    assert item.status == WorkItemStatus.closed.value
