"""Work item service helpers."""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import and_, or_, select

from app.ai.providers.base import as_explicit_ai_error
from app.ai.service import AIService
from app.core.observability.logging import get_logger
from app.models.work_item import WorkItemStatus
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.work_items.categories import STATUS_CATEGORIES

logger = get_logger("app.work_items.service")

# Request-scoped workflow-transition cache key on the session's info dict.
_TRANSITION_CACHE_KEY = "rdtools_workflow_transition_cache"


def invalidate_workflow_transition_cache(db: "AsyncSession") -> None:
    """Drop the cached transition lookups after a workflow write."""
    db.info.pop(_TRANSITION_CACHE_KEY, None)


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

    # Request-scoped memoization (one session per request): bulk endpoints
    # validate many items with the same scope and transition in one call.
    cache_key = (project_id, team_id, current, next_status)
    transition_cache = db.info.setdefault(_TRANSITION_CACHE_KEY, {})
    matched_team_ids = transition_cache.get(cache_key)
    if matched_team_ids is None:
        # Fetch team- and project-scoped candidates in one query, then apply
        # the resolution order in Python: team scope wins over project scope.
        scopes = [and_(WorkflowTransition.team_id.is_(None))]
        if team_id is not None:
            scopes.insert(0, and_(WorkflowTransition.team_id == team_id))
        if project_id is not None:
            scopes = [and_(scope, WorkflowTransition.project_id == project_id) for scope in scopes]

        stmt = select(WorkflowTransition.team_id).where(
            WorkflowTransition.entity_type == WorkflowEntityType.work_item.value,
            WorkflowTransition.from_status == current,
            WorkflowTransition.to_status == next_status,
            WorkflowTransition.is_active.is_(True),
            or_(*scopes),
        )
        matched_team_ids = set((await db.execute(stmt)).scalars().all())
        transition_cache[cache_key] = matched_team_ids

    if team_id is not None and team_id in matched_team_ids:
        logger.info("Configured (team) transition: %s -> %s", current, next_status)
        return
    if None in matched_team_ids:
        logger.info("Configured (project) transition: %s -> %s", current, next_status)
        return
    if current not in STATUS_CATEGORIES or next_status not in STATUS_CATEGORIES:
        raise ValueError(
            f"自定义状态必须配置流转规则：{current} → {next_status}"
        )
    # Fallback to the fixed workflow.
    ensure_status_transition(current, next_status)



async def clarify_raw_intake(
    ai_service: AIService, raw_text: str
) -> dict | str:
    """Use AI to clarify a raw intake text.

    R6-F01: a model failure (error, timeout, empty answer, unusable JSON) is
    surfaced as an explicit HTTP error by the provider/exception handlers. The
    original ``raw_text`` is never replaced by a deterministic template draft.
    """
    try:
        suggestion = await ai_service.clarify_work_item(raw_text)
    except Exception as exc:
        # R6-F01: never answer with a raw-text template. Provider failures are
        # normalised to the documented explicit error (503) so the caller sees a
        # code and the original text is preserved.
        mapped = as_explicit_ai_error(exc)
        if mapped is exc:
            raise
        raise mapped from exc
    logger.debug("AI intake succeeded for raw text (%d chars)", len(raw_text))
    return suggestion


def suggestion_to_json_text(suggestion: dict | str) -> str:
    """Convert a suggestion dict or string to JSON text."""
    if isinstance(suggestion, str):
        return suggestion
    return json.dumps(suggestion, ensure_ascii=False)
