"""Zero-touch, event-driven work item status progression (W10, R24).

Domain events (agent started, evidence emitted, approval granted, CI
verified) drive work items through their lifecycle without anyone dragging
cards. Every transition still goes through the governed
``change_work_item_status`` use case: workflow rules, permissions, CAS
revision checks and audit remain in force. A concurrent change never gets
overwritten — the event is skipped with a warning instead.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import Enum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.status import (
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
)

logger = get_logger("app.work_items.lifecycle")

SYSTEM_ACTOR = "lifecycle_engine"


class LifecycleEvent(str, Enum):
    agent_run_started = "agent_run_started"
    evidence_emitted = "evidence_emitted"
    approval_granted = "approval_granted"
    ci_verified = "ci_verified"


#: Allowed event -> target status hops. An event never moves an item
#: backwards or across an unrelated branch; unmatched hops are no-ops.
EVENT_TARGETS: dict[LifecycleEvent, dict[str, str]] = {
    LifecycleEvent.agent_run_started: {
        WorkItemStatus.needs_triage.value: WorkItemStatus.in_progress.value,
        WorkItemStatus.ready_for_planning.value: WorkItemStatus.in_progress.value,
        WorkItemStatus.needs_review.value: WorkItemStatus.in_progress.value,
    },
    LifecycleEvent.evidence_emitted: {
        WorkItemStatus.in_progress.value: WorkItemStatus.needs_validation.value,
        WorkItemStatus.needs_validation.value: WorkItemStatus.needs_validation.value,
    },
    LifecycleEvent.approval_granted: {
        WorkItemStatus.needs_validation.value: WorkItemStatus.needs_validation.value,
    },
    LifecycleEvent.ci_verified: {
        WorkItemStatus.needs_validation.value: WorkItemStatus.done.value,
        WorkItemStatus.in_progress.value: WorkItemStatus.done.value,
    },
}


@dataclass(frozen=True, slots=True)
class LifecycleOutcome:
    """What the engine actually did for one event."""

    event: LifecycleEvent
    work_item_id: uuid.UUID
    transitioned: bool
    from_status: str | None
    to_status: str | None
    reason: str | None = None


async def handle_lifecycle_event(
    db: AsyncSession,
    event: LifecycleEvent,
    work_item_id: uuid.UUID,
    *,
    actor: User,
    expected_revision: int | None = None,
) -> LifecycleOutcome:
    """Apply one domain event to a work item. Idempotent and conflict-safe."""
    stmt = select(WorkItem).where(WorkItem.id == work_item_id)
    item = (await db.execute(stmt)).scalar_one_or_none()
    if item is None:
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=False,
            from_status=None,
            to_status=None,
            reason="work_item_not_found",
        )

    targets = EVENT_TARGETS.get(event, {})
    target_status = targets.get(item.status)
    if target_status is None or target_status == item.status:
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=False,
            from_status=item.status,
            to_status=None,
            reason="no_transition_for_status",
        )

    before_status = item.status
    try:
        updated = await change_work_item_status(
            db,
            actor,
            work_item_id,
            target_status,
            expected_revision=(
                expected_revision if expected_revision is not None else item.revision
            ),
            work_item=item,
            entrypoint=SYSTEM_ACTOR,
            audit=True,
        )
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=True,
            from_status=before_status,
            to_status=updated.status,
        )
    except WorkItemStatusConflict:
        # CAS conflict: someone changed the item concurrently. Never force it.
        logger.warning(
            "lifecycle %s skipped for %s: concurrent revision change",
            event.value,
            work_item_id,
        )
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=False,
            from_status=item.status,
            to_status=None,
            reason="revision_conflict",
        )
    except WorkItemStatusRejected as exc:
        logger.warning(
            "lifecycle %s rejected for %s: %s", event.value, work_item_id, exc
        )
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=False,
            from_status=item.status,
            to_status=None,
            reason="transition_rejected",
        )
    except WorkItemStatusNotFound:
        return LifecycleOutcome(
            event=event,
            work_item_id=work_item_id,
            transitioned=False,
            from_status=item.status,
            to_status=None,
            reason="work_item_not_found",
        )
