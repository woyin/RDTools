"""Preflight checks for delegating work items to AI execution."""

from __future__ import annotations

import uuid
from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import WorkItem


def unresolved_required_clarifications(questions: object) -> list[str]:
    """Return required questions without answers, preserving their order."""
    if not isinstance(questions, list):
        return []
    unresolved: list[str] = []
    for item in questions:
        if not isinstance(item, Mapping):
            continue
        question = item.get("question")
        answer = item.get("answer")
        if (
            item.get("required", True)
            and isinstance(question, str)
            and question.strip()
            and not (isinstance(answer, str) and answer.strip())
        ):
            unresolved.append(question.strip())
    return unresolved


async def get_unresolved_required_clarifications(
    db: AsyncSession,
    work_item_id: uuid.UUID | None,
) -> list[str]:
    if work_item_id is None:
        return []
    work_item = await db.get(WorkItem, work_item_id)
    return unresolved_required_clarifications(
        work_item.clarification_questions if work_item is not None else None
    )
