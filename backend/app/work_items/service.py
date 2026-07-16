"""Work item service helpers."""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import AIService
from app.core.observability.logging import get_logger
from app.models.work_item import WorkItemStatus

logger = get_logger("app.work_items.service")

ALLOWED_TRANSITIONS = {
    WorkItemStatus.needs_triage.value: {
        WorkItemStatus.needs_review.value,
        WorkItemStatus.ready_for_planning.value,
        WorkItemStatus.in_progress.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.needs_review.value: {
        WorkItemStatus.needs_triage.value,
        WorkItemStatus.ready_for_planning.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.ready_for_planning.value: {
        WorkItemStatus.in_progress.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.in_progress.value: {
        WorkItemStatus.needs_validation.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.needs_validation.value: {
        WorkItemStatus.in_progress.value,
        WorkItemStatus.done.value,
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.done.value: {
        WorkItemStatus.closed.value,
    },
    WorkItemStatus.closed.value: set(),
}


def ensure_status_transition(current: str, next_status: str) -> None:
    """Validate a status transition. Raises ValueError if not allowed."""
    if current == next_status:
        return
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if next_status not in allowed:
        logger.warning(
            "Rejected status transition: %s -> %s",
            current,
            next_status,
            extra={"from_status": current, "to_status": next_status},
        )
        raise ValueError(f"不允许从 {current} 流转到 {next_status}")

    logger.info(
        "Status transition: %s -> %s",
        current,
        next_status,
        extra={"from_status": current, "to_status": next_status},
    )


async def ensure_configured_status_transition(
    db: "AsyncSession",
    project_id,
    team_id,
    current: str,
    next_status: str,
) -> None:
    """Validate a transition against the configurable workflow.

    Resolution order:
      1. Team-scoped workflow transitions (team_id set, same entity_type).
      2. Project-scoped workflow transitions (team_id null, same entity_type).
      3. Fall back to the hardcoded :data:`ALLOWED_TRANSITIONS` table.

    This lets a team customize its own work-item workflow; when no custom
    workflow is configured the historical fixed workflow still applies.
    """
    if current == next_status:
        return
    # No project/team context: there is no configured workflow to consult,
    # so fall straight back to the fixed workflow (avoids matching another
    # project's project-scoped transitions when this work item has none).
    if project_id is None and team_id is None:
        ensure_status_transition(current, next_status)
        return

    from sqlalchemy import select
    from app.models.workflow import WorkflowEntityType, WorkflowTransition

    async def _lookup(tid):
        stmt = select(WorkflowTransition).where(
            WorkflowTransition.entity_type == WorkflowEntityType.work_item.value,
            WorkflowTransition.from_status == current,
            WorkflowTransition.to_status == next_status,
            WorkflowTransition.is_active.is_(True),
        )
        if tid is not None:
            stmt = stmt.where(WorkflowTransition.team_id == tid)
        else:
            stmt = stmt.where(WorkflowTransition.team_id.is_(None))
        if project_id is not None:
            stmt = stmt.where(WorkflowTransition.project_id == project_id)
        result = await db.execute(stmt)
        return result.scalar_one_or_none() is not None

    if team_id is not None and await _lookup(team_id):
        logger.info("Configured (team) transition: %s -> %s", current, next_status)
        return
    if await _lookup(None):
        logger.info("Configured (project) transition: %s -> %s", current, next_status)
        return
    # Fallback to the fixed workflow.
    ensure_status_transition(current, next_status)



async def clarify_raw_intake(
    ai_service: AIService, raw_text: str
) -> tuple[dict | str, bool]:
    """Use AI to clarify a raw intake text. Returns (suggestion, failed)."""
    try:
        suggestion = await ai_service.clarify_work_item(raw_text)
        logger.debug("AI intake succeeded for raw text (%d chars)", len(raw_text))
        return suggestion, False
    except Exception as exc:
        logger.warning(
            "AI intake failed, falling back to raw text: %s",
            exc,
            extra={"error_type": type(exc).__name__},
        )
        return {
            "title": raw_text.strip().splitlines()[0][:120] if raw_text.strip() else "未整理事项",
            "description": raw_text,
            "type": "task",
            "priority": "medium",
            "acceptance_criteria": "",
            "risk": f"AI 整理失败：{exc}",
        }, True


def suggestion_to_json_text(suggestion: dict | str) -> str:
    """Convert a suggestion dict or string to JSON text."""
    if isinstance(suggestion, str):
        return suggestion
    return json.dumps(suggestion, ensure_ascii=False)
