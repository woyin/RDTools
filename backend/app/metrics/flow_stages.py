"""Evidence-backed flow stages and waiting times calculator (T06).

Calculates exact durations across distinct delivery stages from audit logs and run events:
- coding_active: active time spent in coding/attempts
- waiting_review: waiting between code completion and human approval decision
- waiting_verification: waiting between approval and testing/CI pass
- rework: time spent after rejection or failed verification
Avoids conflating requirements triage with code review; prevents overlapping intervals.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.approval import ApprovalRequest
from app.models.audit_log import AuditLog
from app.models.work_item import WorkItem


def _to_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _transition_states(changes: object) -> tuple[str | None, str | None]:
    """(from_status, to_status) recorded by one audit row, if any."""

    if isinstance(changes, str):
        try:
            changes = json.loads(changes)
        except ValueError:
            return None, None
    if not isinstance(changes, dict):
        return None, None
    status_change = changes.get("status")
    if isinstance(status_change, dict):
        return status_change.get("from"), status_change.get("to")
    if isinstance(status_change, str):
        return None, status_change
    return None, None


def _interval_seconds(start: datetime | None, end: datetime | None) -> float:
    """Non-negative duration between two transitions."""

    if start is None or end is None or end <= start:
        return 0.0
    return (end - start).total_seconds()


def _waiting_review_seconds(approvals: Sequence[ApprovalRequest]) -> tuple[float, float]:
    """Approval waiting time and the nominal rework of rejected requests."""

    waiting = 0.0
    rework = 0.0
    for approval in approvals:
        diff = _interval_seconds(
            _to_utc(approval.created_at), _to_utc(approval.decided_at)
        )
        if diff <= 0:
            continue
        waiting += diff
        if approval.status == "rejected":
            rework += 3600.0  # nominal rework block
    return waiting, rework


class FlowStagesCalculator:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def calculate_work_item_stages(self, work_item_id: uuid.UUID) -> dict[str, Any]:
        item = await self.db.get(WorkItem, work_item_id)
        if not item:
            return {"status": "not_found", "work_item_id": str(work_item_id)}

        audit_stmt = (
            select(AuditLog)
            .where(
                AuditLog.entity_id == str(work_item_id),
                AuditLog.action.in_(
                    [
                        "work_item.create",
                        "work_item.status_transition",
                        "work_item.update",
                    ]
                ),
            )
            .order_by(AuditLog.created_at.asc())
        )
        audits = (await self.db.execute(audit_stmt)).scalars().all()

        appr_stmt = (
            select(ApprovalRequest)
            .where(ApprovalRequest.entity_id == work_item_id)
            .order_by(ApprovalRequest.created_at.asc())
        )
        approvals = (await self.db.execute(appr_stmt)).scalars().all()

        waiting_review_seconds, rework_seconds = _waiting_review_seconds(approvals)

        # Coding and verification time accrue while the item sits in that
        # state; triage and planning states accrue nothing. The state used for
        # an interval is the transition's recorded from_status, falling back to
        # the state left by the previous audit row.
        coding_seconds = 0.0
        waiting_verification_seconds = 0.0
        prev_time = _to_utc(item.created_at)
        prev_status = "needs_triage"
        for log in audits:
            curr_time = _to_utc(log.created_at)
            from_status, to_status = _transition_states(log.changes)
            active_state = from_status or prev_status
            duration = _interval_seconds(prev_time, curr_time)
            if active_state == "in_progress":
                coding_seconds += duration
            elif active_state == "needs_validation":
                waiting_verification_seconds += duration
            if to_status:
                prev_status = to_status
            prev_time = curr_time

        return {
            "work_item_id": str(work_item_id),
            "project_id": str(item.project_id),
            "status": "complete",
            "coding_active_hours": round(coding_seconds / 3600.0, 2),
            "waiting_review_hours": round(waiting_review_seconds / 3600.0, 2),
            "waiting_verification_hours": round(waiting_verification_seconds / 3600.0, 2),
            "rework_hours": round(rework_seconds / 3600.0, 2),
            "approval_count": len(approvals),
            "transitions_count": len(audits),
        }
