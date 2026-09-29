"""Label application use cases for Work Items (JR-M03).

Labels are project-scoped and matched case-insensitively: the first casing
seen wins for display, later spellings resolve to the same row. Writes use
replace-all semantics — passing ``labels`` on create or update replaces the
item's full label set in the same transaction as the rest of the change.
"""

from __future__ import annotations

import re
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.label import Label
from app.models.work_item import WorkItem

# The historical free-text ``tags`` column stores tokens joined by ", " but
# users also typed other separators; keep one canonical splitter for both
# the legacy migration and the deprecated tags parsing.
TAG_SPLIT_RE = re.compile(r"[,;，；\n]+")


def parse_tag_tokens(raw: str | None) -> list[str]:
    """Split legacy ``tags`` text into display tokens, keeping casing.

    Empty tokens are dropped and duplicates are deduplicated
    case-insensitively (first casing wins). Tokens containing ``:`` are the
    structured/managed tags written by value_maps and requirements services
    (``requirement_type:``、``value:``、``metric:``、``persona:`` prefixes) —
    they stay metadata, not user labels, and are excluded.
    """

    if not raw:
        return []
    seen: set[str] = set()
    tokens: list[str] = []
    for chunk in TAG_SPLIT_RE.split(raw):
        token = chunk.strip()
        if not token or ":" in token:
            continue
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        tokens.append(token)
    return tokens


async def get_or_create_label(
    db: AsyncSession, project_id: uuid.UUID, name: str
) -> Label:
    """Fetch the project label by case-insensitive name, creating it once."""

    name = name.strip()
    name_lower = name.lower()[:100]
    existing = await db.scalar(
        select(Label).where(Label.project_id == project_id, Label.name_lower == name_lower)
    )
    if existing is not None:
        return existing
    label = Label(project_id=project_id, name=name[:100], name_lower=name_lower)
    db.add(label)
    try:
        await db.flush()
    except IntegrityError:
        # Concurrent creation raced the unique constraint: re-read the winner.
        await db.rollback()
        winner = await db.scalar(
            select(Label).where(
                Label.project_id == project_id, Label.name_lower == name_lower
            )
        )
        if winner is None:
            raise
        return winner
    return label


async def apply_labels(
    db: AsyncSession,
    work_item: WorkItem,
    names: list[str],
    *,
    project_id: uuid.UUID | None,
) -> None:
    """Replace the item's labels with ``names`` (replace-all semantics).

    Names are stripped; empty entries are ignored; duplicates collapse
    case-insensitively. Requires a project-scoped item — labels without a
    project have no home, so callers must not pass labels for orphan items.
    """

    if project_id is None:
        return
    seen: set[str] = set()
    labels: list[Label] = []
    for name in names:
        token = (name or "").strip()
        if not token:
            continue
        key = token.lower()[:100]
        if key in seen:
            continue
        seen.add(key)
        labels.append(await get_or_create_label(db, project_id, token))
    work_item.labels = labels
    await db.flush()
