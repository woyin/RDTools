"""Search service: converts filter conditions to SQLAlchemy queries."""

from __future__ import annotations

import json

from sqlalchemy import String, and_, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.filters.schemas import FilterCondition
from app.models.work_item import WorkItem
from app.core.observability.logging import get_logger

logger = get_logger("app.filters.service")


class SearchService:
    """Builds dynamic queries from filter conditions."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def search(self, conditions: list[FilterCondition], project_id=None, sort: dict | None = None, limit: int = 100) -> list[WorkItem]:
        stmt = select(WorkItem)
        if project_id:
            stmt = stmt.where(WorkItem.project_id == project_id)
        for cond in conditions:
            stmt = self._apply_condition(stmt, cond)
        if sort:
            stmt = self._apply_sort(stmt, sort)
        stmt = stmt.order_by(WorkItem.created_at.desc()).limit(limit)
        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    @staticmethod
    def _apply_condition(stmt, cond: FilterCondition):
        """Translate a single filter condition into a SQLAlchemy WHERE clause.

        Operators: eq, ne, contains (ILIKE), gt/lt/gte/lte, in (list or scalar),
        is_empty / is_not_empty (NULL or empty-string aware).
        """
        col = _get_column(cond.field)
        op = cond.operator
        val = cond.value

        handlers = {
            "eq": lambda: stmt.where(col == val),
            "ne": lambda: stmt.where(col != val),
            "contains": lambda: stmt.where(cast(col, String).ilike(f"%{val}%")),
            "gt": lambda: stmt.where(col > val),
            "lt": lambda: stmt.where(col < val),
            "gte": lambda: stmt.where(col >= val),
            "lte": lambda: stmt.where(col <= val),
            "in": lambda: stmt.where(col.in_(val) if isinstance(val, list) else col == val),
            "is_empty": lambda: stmt.where(or_(col.is_(None), cast(col, String) == "")),
            "is_not_empty": lambda: stmt.where(col.isnot(None), cast(col, String) != ""),
        }
        handler = handlers.get(op)
        return handler() if handler else stmt

    @staticmethod
    def _apply_sort(stmt, sort: dict):
        field = sort.get("field", "created_at")
        direction = sort.get("direction", "desc")
        col = _get_column(field)
        if direction == "asc":
            return stmt.order_by(col.asc())
        return stmt.order_by(col.desc())


def _get_column(field_name: str):
    """Map a field name string to a WorkItem column."""
    mapping = {
        "title": WorkItem.title,
        "description": WorkItem.description,
        "type": WorkItem.type,
        "status": WorkItem.status,
        "priority": WorkItem.priority,
        "owner_id": WorkItem.owner_id,
        "project_id": WorkItem.project_id,
        "team_id": WorkItem.team_id,
        "portfolio_id": WorkItem.portfolio_id,
        "parent_id": WorkItem.parent_id,
        "tags": WorkItem.tags,
        "due_date": WorkItem.due_date,
        "start_date": WorkItem.start_date,
        "completion_percentage": WorkItem.completion_percentage,
        "original_estimate": WorkItem.original_estimate,
        "remaining_estimate": WorkItem.remaining_estimate,
        "created_at": WorkItem.created_at,
        "updated_at": WorkItem.updated_at,
    }
    return mapping.get(field_name, WorkItem.title)
