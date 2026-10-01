"""JR-U05: RQL field metadata — the single source of truth for the parser,
the compiler and the suggest endpoint.

``fixVersion`` is intentionally absent: the WorkItem model has no fix
version column yet (see JR-U01 execution log), so the field is rejected
with "未知字段" instead of silently matching nothing.
"""

from __future__ import annotations

# Supported query fields, in documentation order.
RQL_FIELDS: tuple[str, ...] = (
    "project",
    "key",
    "type",
    "status",
    "statusCategory",
    "priority",
    "assignee",
    "reporter",
    "labels",
    "component",
    "sprint",
    "parent",
    "epic",
    "resolution",
    "storyPoints",
    "requirementKind",
    "created",
    "updated",
    "due",
    "text",
)

RQL_FIELDS_SET = frozenset(RQL_FIELDS)

# Fields usable in ORDER BY (the rest have no meaningful total order;
# ``key`` is ordered by project key and numeric sequence).
RQL_SORTABLE_FIELDS: tuple[str, ...] = (
    "key",
    "type",
    "status",
    "priority",
    "resolution",
    "storyPoints",
    "requirementKind",
    "created",
    "updated",
    "due",
)

# status → statusCategory mapping (JR-U05: category is derived, never stored).
STATUS_CATEGORIES: dict[str, tuple[str, ...]] = {
    "todo": ("needs_triage", "needs_review", "ready_for_planning"),
    "in_progress": ("in_progress", "needs_validation"),
    "done": ("done", "closed"),
}

# Static value suggestions per field (for GET /search/rql/suggest).
SUGGEST_VALUES: dict[str, tuple[str, ...]] = {
    "type": (
        "requirement",
        "epic",
        "story",
        "subtask",
        "bug",
        "change",
        "task",
        "idea",
        "decision_follow_up",
        "technical_debt",
    ),
    "status": (
        "needs_triage",
        "needs_review",
        "ready_for_planning",
        "in_progress",
        "needs_validation",
        "done",
        "closed",
    ),
    "statusCategory": tuple(STATUS_CATEGORIES),
    "priority": ("critical", "high", "medium", "low"),
    "resolution": ("done", "wont_do", "duplicate"),
    "requirementKind": ("functional", "non_functional"),
}

RQL_FUNCTIONS: tuple[str, ...] = (
    "currentUser()",
    "openSprints()",
    "closedSprints()",
    "now()",
    "startOfDay()",
    "startOfDay(-7d)",
    "startOfWeek()",
)
