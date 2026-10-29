"""Legacy filter-condition → RQL conversion (JR-U06).

Saved filters used to store a JSON list of ``FilterCondition`` objects. The
navigator stores RQL instead; this module converts legacy conditions to RQL so
existing filters keep returning identical results. Conditions that cannot be
expressed in RQL (unsupported field/operator combinations, unresolvable
project references, unquotable values) are returned in a report instead of
being silently dropped.

The conversion itself is a pure sync function; callers resolve project
references (legacy conditions store project UUIDs, RQL speaks project keys)
via :func:`collect_project_keys` (async, for request paths) or a plain sync
query (inside migrations).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.filters.schemas import FilterCondition
from app.models.project import Project
from app.search.rql.errors import RqlError
from app.search.rql.fields import RQL_FIELDS
from app.search.rql.parser import parse as parse_rql

# Legacy condition field → RQL field. ``None`` means "cannot be expressed".
_FIELD_MAP: dict[str, str | None] = {
    "title": "text",
    "description": "text",
    "type": "type",
    "status": "status",
    "priority": "priority",
    "owner_id": "assignee",
    "project_id": "project",
    "parent_id": "parent",
    "due_date": "due",
    "created_at": "created",
    "updated_at": "updated",
    # Not expressible in RQL (surfaced via the migration report):
    "team_id": None,
    "portfolio_id": None,
    "tags": None,
    "completion_percentage": None,
    "original_estimate": None,
    "remaining_estimate": None,
    "start_date": None,
    "acceptance_criteria": None,
}

_OP_MAP = {"eq": "=", "ne": "!=", "gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
_IN_OPS = {"in": "IN"}
_EMPTY_OPS = {"is_empty": "IS EMPTY", "is_not_empty": "IS NOT EMPTY"}
# text only supports ~ / !~; comparisons like text = "x" do not exist.
_TEXT_OP_MAP = {"contains": "~", "not_contains": "!~"}


def _quote(value: str) -> str | None:
    """Quote a value for RQL; returns None when it cannot be quoted safely."""
    if "'" in value and '"' in value:
        return None
    if "'" in value:
        return f'"{value}"'
    return f"'{value}'"


async def collect_project_keys(db: AsyncSession, conditions: list[FilterCondition]) -> dict[str, str]:
    """Resolve project UUIDs referenced by conditions to project keys."""
    wanted: set[uuid.UUID] = set()
    for cond in conditions:
        if cond.field == "project_id":
            values = cond.value if isinstance(cond.value, list) else [cond.value]
            for value in values:
                try:
                    wanted.add(uuid.UUID(str(value)))
                except ValueError:
                    continue
    if not wanted:
        return {}
    rows = (
        await db.execute(select(Project.id, Project.key).where(Project.id.in_(wanted)))
    ).all()
    return {str(row[0]): row[1] for row in rows}


def _entry(cond: FilterCondition) -> dict:
    return {"field": cond.field, "operator": cond.operator, "value": cond.value}


def _operator_fragment(rql_field: str, op: str) -> str | None:
    """RQL operator keyword for one condition operator, None when unsupported."""

    if rql_field == "text":
        return _TEXT_OP_MAP.get(op)
    if op in _OP_MAP:
        return _OP_MAP[op]
    if op in _IN_OPS:
        return _IN_OPS[op]
    return None


def _render_values(
    values: list, rql_field: str, project_keys: dict[str, str]
) -> tuple[list[str], str | None]:
    """Quote every value; a reason means the whole condition must be skipped."""

    rendered: list[str] = []
    for value in values:
        text_value = str(value)
        if rql_field == "project":
            key = project_keys.get(text_value)
            if key is None:
                return [], "project 值无法解析为项目 key"
            text_value = key
        quoted = _quote(text_value)
        if quoted is None:
            return [], "条件值同时包含单双引号，无法安全引用"
        rendered.append(quoted)
    return rendered, None


def _condition_fragment(
    cond: FilterCondition, project_keys: dict[str, str], report: list[dict]
) -> str | None:
    """One RQL fragment, or None after recording why the condition was skipped."""

    entry = _entry(cond)
    rql_field = _FIELD_MAP.get(cond.field)
    if cond.field not in _FIELD_MAP:
        entry["reason"] = f"未知字段 {cond.field}"
        report.append(entry)
        return None
    if rql_field is None:
        entry["reason"] = f"字段 {cond.field} 无法映射到 RQL 字段"
        report.append(entry)
        return None

    op = cond.operator
    if rql_field != "text" and op in _EMPTY_OPS:
        return f"{rql_field} {_EMPTY_OPS[op]}"
    fragment_op = _operator_fragment(rql_field, op)
    if fragment_op is None:
        entry["reason"] = (
            f"text 字段不支持运算符 {op}（仅支持 contains/not_contains）"
            if rql_field == "text"
            else f"运算符 {op} 无 RQL 等价"
        )
        report.append(entry)
        return None

    values = cond.value if isinstance(cond.value, list) else [cond.value]
    if not values or any(value is None for value in values):
        entry["reason"] = "条件值缺失，无法转换"
        report.append(entry)
        return None
    rendered, reason = _render_values(values, rql_field, project_keys)
    if reason is not None:
        entry["reason"] = reason
        report.append(entry)
        return None

    if fragment_op == "IN":
        return f"{rql_field} IN ({', '.join(rendered)})"
    return f"{rql_field} {fragment_op} {rendered[0]}"


def conditions_to_rql(
    conditions: list[FilterCondition],
    sort: dict | None = None,
    project_keys: dict[str, str] | None = None,
) -> tuple[str | None, list[dict]]:
    """Convert legacy conditions to an RQL string.

    Returns ``(rql, report)``. ``rql`` is None when nothing could be
    converted; the report lists every skipped condition with a reason so
    callers can surface a migration report.
    """
    project_keys = project_keys or {}
    report: list[dict] = []
    parts: list[str] = []

    for cond in conditions:
        fragment = _condition_fragment(cond, project_keys, report)
        if fragment is not None:
            parts.append(fragment)

    rql: str | None = None
    if parts:
        rql = " AND ".join(parts)
        if sort:
            field = str(sort.get("field", ""))
            direction = str(sort.get("direction", "desc")).upper()
            mapped = _FIELD_MAP.get(field)
            if mapped and mapped in RQL_FIELDS and direction in ("ASC", "DESC"):
                rql = f"{rql} ORDER BY {mapped} {direction}"
        try:
            parse_rql(rql)
        except RqlError:
            return None, report or [
                {"field": "-", "operator": "-", "value": None,
                 "reason": "生成的 RQL 无法通过解析校验"}
            ]
    return rql, report
