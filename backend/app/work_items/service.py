"""Work item service helpers."""

import json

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
