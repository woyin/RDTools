"""Application services for Work Item intake and import flows.

The router owns HTTP concerns (permissions and response models); this module
owns the business rules for turning raw text into Work Items and preserving
the source provenance.  Keeping those rules here also makes the batch path
use one flush and one read instead of doing database work for every item.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.work_item import IntakeSource, WorkItem
from app.work_items.commands import assign_backlog_tail_rank, assign_backlog_tail_ranks
from app.work_items.keys import allocate_work_item_number
from app.work_items.operations import load_work_items_in_order
from app.work_items.service import suggestion_to_json_text


@dataclass(frozen=True, slots=True)
class IntakeDraft:
    """Normalized fields used to create one Work Item from raw intake."""

    raw_text: str
    title: str
    description: str
    item_type: str
    priority: str
    acceptance_criteria: str | None
    risk: str | None


@dataclass(frozen=True, slots=True)
class ImportDraft:
    """Validated raw item ready for batch persistence."""

    raw_text: str
    source_reference: str | None


@dataclass(frozen=True, slots=True)
class ImportFailure:
    """A user-correctable import row failure."""

    index: int
    raw_text: str
    reason: str


def first_line_or_default(raw_text: str, default: str = "未整理事项") -> str:
    """Return a bounded title without assuming that raw text has a line."""

    stripped = raw_text.strip()
    return (stripped.splitlines()[0][:120] if stripped else default)


def build_intake_draft(raw_text: str, suggestion: dict | str) -> IntakeDraft:
    """Merge an AI suggestion with safe defaults for a persisted Work Item."""

    if isinstance(suggestion, dict):
        title = suggestion.get("title")
        description = suggestion.get("description")
        item_type = suggestion.get("type")
        priority = suggestion.get("priority")
        acceptance_criteria = suggestion.get("acceptance_criteria")
        risk = suggestion.get("risk")
    else:
        title = description = item_type = priority = acceptance_criteria = risk = None
    return IntakeDraft(
        raw_text=raw_text,
        title=title or first_line_or_default(raw_text),
        description=description or raw_text,
        item_type=item_type or "task",
        priority=priority or "medium",
        acceptance_criteria=acceptance_criteria,
        risk=risk,
    )


def validate_import_items(
    items: Sequence[tuple[str, str | None]],
) -> tuple[list[ImportDraft], list[ImportFailure]]:
    """Validate import rows while retaining valid rows and input ordering."""

    valid: list[ImportDraft] = []
    failed: list[ImportFailure] = []
    for index, (raw_text, source_reference) in enumerate(items):
        raw = raw_text.strip()
        if not raw:
            failed.append(ImportFailure(index, raw_text, "内容为空"))
            continue
        if len(raw) > 5000:
            failed.append(ImportFailure(index, raw_text[:120], "内容超过 5000 字"))
            continue
        valid.append(ImportDraft(raw_text=raw, source_reference=source_reference))
    return valid, failed


def _work_item_from_draft(
    draft: IntakeDraft,
    *,
    reporter_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> WorkItem:
    return WorkItem(
        title=draft.title,
        description=draft.description,
        type=draft.item_type,
        priority=draft.priority,
        status="needs_triage",
        portfolio_id=portfolio_id,
        team_id=team_id,
        project_id=project_id,
        acceptance_criteria=draft.acceptance_criteria,
        risk=draft.risk,
        reporter_id=reporter_id,
    )


def _import_work_item(
    draft: ImportDraft,
    *,
    reporter_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> WorkItem:
    return WorkItem(
        title=first_line_or_default(draft.raw_text),
        description=draft.raw_text,
        type="task",
        status="needs_triage",
        priority="medium",
        portfolio_id=portfolio_id,
        team_id=team_id,
        project_id=project_id,
        source_summary=draft.source_reference,
        reporter_id=reporter_id,
    )


async def persist_intake(
    db: AsyncSession,
    *,
    draft: IntakeDraft,
    suggestion: dict | str,
    source_type: str,
    source_url: str | None,
    source_reference: str | None,
    created_by_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> tuple[WorkItem, IntakeSource]:
    """Persist one Work Item and its provenance in one transaction step."""

    work_item = _work_item_from_draft(
        draft,
        reporter_id=created_by_id,
        portfolio_id=portfolio_id,
        team_id=team_id,
        project_id=project_id,
    )
    if project_id is not None:
        # JR-M01: project-scoped number in the same transaction step.
        work_item.number = await allocate_work_item_number(db, project_id)
        # JR-M04: adopted drafts land at the backlog tail.
        await assign_backlog_tail_rank(db, work_item, project_id)
    intake = IntakeSource(
        work_item=work_item,
        source_type=source_type,
        raw_text=draft.raw_text,
        source_url=source_url,
        source_reference=source_reference,
        created_by_id=created_by_id,
        ai_suggestion=suggestion_to_json_text(suggestion),
    )
    db.add_all([work_item, intake])
    await db.flush()
    await db.refresh(work_item)
    await db.refresh(intake)
    return work_item, intake


async def persist_import(
    db: AsyncSession,
    *,
    drafts: Sequence[ImportDraft],
    source_type: str,
    created_by_id: uuid.UUID,
    portfolio_id: uuid.UUID | None,
    team_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> list[WorkItem]:
    """Persist valid import rows with a fixed number of write/read steps."""

    work_items = [
        _import_work_item(
            draft,
            reporter_id=created_by_id,
            portfolio_id=portfolio_id,
            team_id=team_id,
            project_id=project_id,
        )
        for draft in drafts
    ]
    if project_id is not None:
        # JR-M01: sequential numbers for the whole batch, same transaction.
        for work_item in work_items:
            work_item.number = await allocate_work_item_number(db, project_id)
        # JR-M04: imported items keep input order at the backlog tail; the
        # batch variant reads max(rank) once and increments in memory
        # (pending rows are not flushed, so a per-item max would collide).
        await assign_backlog_tail_ranks(db, work_items, project_id)
    intakes = [
        IntakeSource(
            work_item=work_item,
            source_type=source_type,
            raw_text=draft.raw_text,
            source_reference=draft.source_reference,
            created_by_id=created_by_id,
        )
        for draft, work_item in zip(drafts, work_items, strict=True)
    ]
    if not work_items:
        return []
    db.add_all([*work_items, *intakes])
    await db.flush()

    # Server defaults (created_at/updated_at) are loaded together.  The helper
    # maps by ID so the response keeps the caller's order.
    return await load_work_items_in_order(db, [item.id for item in work_items])


def import_failure_dict(failure: ImportFailure) -> dict[str, Any]:
    """Convert a domain failure into the public response shape."""

    return {
        "index": failure.index,
        "raw_text": failure.raw_text,
        "reason": failure.reason,
    }
