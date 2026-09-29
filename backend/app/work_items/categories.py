"""JR-W01: status categories for governed lifecycle decisions.

A status *name* is configuration; the lifecycle meaning (has work
started? has it finished?) is the *category*. Governance code (WIP
metrics, resolution defaults, throughput) must read the category, not
compare names, so adding a status never silently changes lifecycle
semantics.

Categories:
- ``todo``: not started (triage / review / planning queue);
- ``in_progress``: work happening or awaiting validation;
- ``done``: finished (``done`` and terminal ``closed``).
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

StatusCategory = Literal["todo", "in_progress", "done"]

#: Every built-in WorkItemStatus mapped to its lifecycle category.
#: ``needs_review`` is the pre-work review queue (triage -> review ->
#: planning -> in_progress), so it stays in ``todo`` — verified against
#: ALLOWED_TRANSITIONS and the seeded workflow rules (JR-W01).
STATUS_CATEGORIES: dict[str, StatusCategory] = {
    "needs_triage": "todo",
    "needs_review": "todo",
    "ready_for_planning": "todo",
    "in_progress": "in_progress",
    "needs_validation": "in_progress",
    "done": "done",
    "closed": "done",
}


def status_category(status: str) -> StatusCategory:
    """The lifecycle category of a status; unknown statuses are a bug."""

    try:
        return STATUS_CATEGORIES[status]
    except KeyError:
        raise ValueError(f"未知事项状态: {status}") from None


@lru_cache(maxsize=None)
def statuses_in_category(category: str) -> frozenset[str]:
    """All statuses belonging to a category (derived, never hardcoded).

    Cached so constants derived at import time stay identity-stable.
    """

    return frozenset(
        status for status, own in STATUS_CATEGORIES.items() if own == category
    )
