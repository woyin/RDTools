"""Work item service helpers."""

import json

from app.ai.service import AIService
from app.models.work_item import WorkItemStatus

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
    if current == next_status:
        return
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if next_status not in allowed:
        raise ValueError(f"不允许从 {current} 流转到 {next_status}")


async def clarify_raw_intake(ai_service: AIService, raw_text: str) -> tuple[dict | str, bool]:
    try:
        suggestion = await ai_service.clarify_work_item(raw_text)
        return suggestion, False
    except Exception as exc:
        return {
            "title": raw_text.strip().splitlines()[0][:120] if raw_text.strip() else "未整理事项",
            "description": raw_text,
            "type": "task",
            "priority": "medium",
            "acceptance_criteria": "",
            "risk": f"AI 整理失败：{exc}",
        }, True


def suggestion_to_json_text(suggestion: dict | str) -> str:
    if isinstance(suggestion, str):
        return suggestion
    return json.dumps(suggestion, ensure_ascii=False)
