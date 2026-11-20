"""F2: render one Work Item as a Markdown task book (byte-stable export).

The template, the source mapping and every ordering rule are frozen by
product-design.md §4.2, so the Go candidate can reproduce the same bytes for
the same (id, revision). The renderer therefore never reads the clock, the
current user, AI suggestions or another member's private data, and it writes
nothing (no audit row, no revision bump).

Frozen rendering rules beyond the template itself:

- a missing or empty value renders as 未知; a section without content keeps
  its heading and renders 未知;
- body text is embedded verbatim (no Markdown escaping); trailing newlines of
  a body value are dropped so block spacing stays fixed and the document ends
  with exactly one newline;
- sprint renders 名称 (start ~ end), each date as ISO-8601 or 未知;
- a parent/dependency in the same project renders "KEY 标题", anything else
  only its key (cross-project titles never leak);
- dependencies render blocks first, then blocked_by, each sorted by key.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.sprint import Sprint, SprintItem, SprintStatus
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink, WorkItemLinkType

UNKNOWN = "未知"


def _value(value: str | None) -> str:
    """A missing or empty value renders as 未知."""
    if value is None or value == "":
        return UNKNOWN
    return value


def _body(value: str | None) -> str:
    """Body text verbatim, minus trailing newlines that would break spacing."""
    if value is None or value == "":
        return UNKNOWN
    return value.rstrip("\n")


def _day(value: date | None) -> str:
    return value.isoformat() if value is not None else UNKNOWN


def _key(item: WorkItem) -> str:
    return item.key or UNKNOWN


def _reference(item: WorkItem, project_id: uuid.UUID | None) -> str:
    """KEY plus title only inside the exported item's own project."""
    key = _key(item)
    if project_id is not None and item.project_id == project_id:
        return f"{key} {item.title}"
    return key


async def _sprint_value(db: AsyncSession, work_item: WorkItem) -> str:
    """The planning/active sprint membership: 名称 (start ~ end)."""
    row = (
        await db.execute(
            select(Sprint.name, Sprint.start_date, Sprint.end_date)
            .join(SprintItem, SprintItem.sprint_id == Sprint.id)
            .where(
                SprintItem.work_item_id == work_item.id,
                Sprint.status.in_((SprintStatus.planning, SprintStatus.active)),
            )
            .order_by(Sprint.name, Sprint.id)
        )
    ).first()
    if row is None:
        return UNKNOWN
    name, start_date, end_date = row
    return f"{name} ({_day(start_date)} ~ {_day(end_date)})"


async def _dependency_lines(db: AsyncSession, work_item: WorkItem) -> list[str]:
    """blocks lines then blocked_by lines, each sorted by counterpart key.

    Rows follow the canonical reading used elsewhere in the code base: a
    ``blocks`` row means source blocks target, a ``blocked_by`` row means
    source is blocked by target.
    """
    links = (
        await db.execute(
            select(WorkItemLink).where(
                WorkItemLink.link_type.in_(
                    (WorkItemLinkType.blocks.value, WorkItemLinkType.blocked_by.value)
                ),
                or_(
                    WorkItemLink.source_id == work_item.id,
                    WorkItemLink.target_id == work_item.id,
                ),
            )
        )
    ).scalars().all()

    counterpart_ids: dict[str, set[uuid.UUID]] = {"blocks": set(), "blocked_by": set()}
    for link in links:
        if link.link_type == WorkItemLinkType.blocks.value:
            blocker_id, blocked_id = link.source_id, link.target_id
        else:
            blocked_id, blocker_id = link.source_id, link.target_id
        if blocker_id == work_item.id:
            counterpart_ids["blocks"].add(blocked_id)
        elif blocked_id == work_item.id:
            counterpart_ids["blocked_by"].add(blocker_id)

    wanted = counterpart_ids["blocks"] | counterpart_ids["blocked_by"]
    if not wanted:
        return []

    items = (
        await db.execute(select(WorkItem).where(WorkItem.id.in_(wanted)))
    ).scalars().all()
    by_id = {item.id: item for item in items}

    lines: list[str] = []
    for link_type in ("blocks", "blocked_by"):
        references = [
            (item.key or UNKNOWN, _reference(item, work_item.project_id))
            for item in (by_id.get(item_id) for item_id in counterpart_ids[link_type])
            if item is not None
        ]
        for _, reference in sorted(references, key=lambda pair: (pair[0], pair[1])):
            lines.append(f"- {link_type}: {reference}")
    return lines


def _acceptance_lines(work_item: WorkItem) -> list[str]:
    """验收项 lines: entries with an id sort by id, id-less entries keep order last."""
    identified: list[tuple[str, str]] = []
    unidentified: list[str] = []
    for entry in work_item.acceptance_items or []:
        text = entry.get("text") if isinstance(entry, dict) else entry
        entry_id = entry.get("id") if isinstance(entry, dict) else None
        line = f"- [{entry_id or UNKNOWN}] {_value(text)}"
        if entry_id:
            identified.append((str(entry_id), line))
        else:
            unidentified.append(line)
    return [line for _, line in sorted(identified, key=lambda pair: pair[0])] + unidentified


def _question_lines(work_item: WorkItem) -> list[str]:
    """未决问题 lines: question text in stored order."""
    lines: list[str] = []
    for entry in work_item.clarification_questions or []:
        question = entry.get("question") if isinstance(entry, dict) else entry
        lines.append(f"- {_value(question)}")
    return lines


def _label_value(work_item: WorkItem) -> str:
    names = sorted({label.name for label in work_item.labels})
    return ", ".join(names) if names else UNKNOWN


async def render_task_book(db: AsyncSession, work_item: WorkItem) -> str:
    """Render one work item as the frozen Markdown task book."""
    # Parent and owner are loaded explicitly: the export must not depend on
    # eager-loader configuration of the shared WorkItem mapper.
    parent = (
        await db.get(WorkItem, work_item.parent_id)
        if work_item.parent_id is not None
        else None
    )
    owner = (
        await db.get(User, work_item.owner_id)
        if work_item.owner_id is not None
        else None
    )
    owner_value = _value((owner.full_name or owner.username) if owner is not None else None)
    parent_value = (
        _reference(parent, work_item.project_id) if parent is not None else UNKNOWN
    )

    blocks = [
        f"# {_key(work_item)} {work_item.title}",
        "\n".join(
            [
                f"- key: {_key(work_item)}",
                f"- revision: {work_item.revision}",
                f"- type: {work_item.type}",
                f"- status: {work_item.status}",
                f"- priority: {work_item.priority}",
                f"- owner: {owner_value}",
                f"- sprint: {await _sprint_value(db, work_item)}",
                f"- parent: {parent_value}",
                f"- labels: {_label_value(work_item)}",
            ]
        ),
        "## 目标\n\n" + _body(work_item.description),
        "## 来源范围与约束\n\n" + _body(work_item.execution_constraints),
        "## 验收标准\n\n"
        + _body(work_item.acceptance_criteria)
        + "\n\n### 验收项\n\n"
        + ("\n".join(_acceptance_lines(work_item)) or UNKNOWN),
        "## 未决问题\n\n" + ("\n".join(_question_lines(work_item)) or UNKNOWN),
        "## 依赖\n\n" + ("\n".join(await _dependency_lines(db, work_item)) or UNKNOWN),
    ]
    return "\n\n".join(blocks) + "\n"
