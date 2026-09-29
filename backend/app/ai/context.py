"""AI context manager: builds project context from the database with a TTL cache."""

from __future__ import annotations

import time
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.knowledge.learned_constraints import get_context_constraints
from app.models.sprint import Sprint, SprintItem
from app.models.work_item import WorkItem


class AIContextManager:
    """Builds and caches project context for AI prompts.

    Cache TTL is 5 minutes per project. Callers must supply an ``AsyncSession``.
    """

    _CACHE_TTL = 300  # seconds

    def __init__(self) -> None:
        self._cache: dict[uuid.UUID, tuple[float, dict[str, Any]]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def get_project_context(
        self, db: AsyncSession, project_id: uuid.UUID
    ) -> dict[str, Any]:
        """Return a structured context dict for *project_id*, using cache."""
        now = time.time()
        cached = self._cache.get(project_id)
        if cached and (now - cached[0]) < self._CACHE_TTL:
            return cached[1]

        ctx = await self._build_context(db, project_id)
        self._cache[project_id] = (now, ctx)
        return ctx

    async def get_sprint_context(
        self, db: AsyncSession, sprint_id: uuid.UUID
    ) -> dict[str, Any]:
        """Return context for a specific sprint."""
        result = await db.execute(select(Sprint).where(Sprint.id == sprint_id))
        sprint = result.scalar_one_or_none()
        if not sprint:
            return {}

        result = await db.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint_id)
        )
        items = result.scalars().all()

        return {
            "sprint": {
                "id": str(sprint.id),
                "name": sprint.name,
                "goal": sprint.goal,
                "status": sprint.status,
                "start_date": str(sprint.start_date) if sprint.start_date else None,
                "end_date": str(sprint.end_date) if sprint.end_date else None,
            },
            "items": [
                {
                    "id": str(item.id),
                    "work_item_id": str(item.work_item_id),
                    "title": item.work_item.title,
                    "status": item.work_item.status,
                    "item_type": item.work_item.type,
                    "story_points": item.work_item.story_points,
                }
                for item in items
            ],
        }

    def invalidate(self, project_id: uuid.UUID | None = None) -> None:
        """Drop cached entries.  If *project_id* is ``None``, flush all."""
        if project_id is None:
            self._cache.clear()
        else:
            self._cache.pop(project_id, None)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _build_context(
        self, db: AsyncSession, project_id: uuid.UUID
    ) -> dict[str, Any]:
        # JR-M08: requirement-kind items surface in the requirements section,
        # so the work_items listing keeps the pre-merge shape.
        wi_result = await db.execute(
            select(WorkItem).where(
                WorkItem.project_id == project_id,
                WorkItem.requirement_kind.is_(None),
            )
        )
        work_items = wi_result.scalars().all()

        # Requirements (JR-M08: requirement-kind work items)
        req_result = await db.execute(
            select(WorkItem).where(
                WorkItem.project_id == project_id,
                WorkItem.requirement_kind.is_not(None),
            )
        )
        requirements = req_result.scalars().all()

        # Sprints
        sp_result = await db.execute(
            select(Sprint).where(Sprint.project_id == project_id)
        )
        sprints = sp_result.scalars().all()

        # Statistics
        status_counts: dict[str, int] = {}
        for wi in work_items:
            status_counts[wi.status] = status_counts.get(wi.status, 0) + 1

        req_status_counts: dict[str, int] = {}
        for req in requirements:
            req_status_counts[req.status] = req_status_counts.get(req.status, 0) + 1

        ctx = {
            "project_id": str(project_id),
            "work_items": [
                {
                    "id": str(wi.id),
                    "title": wi.title,
                    "type": wi.type,
                    "status": wi.status,
                    "priority": wi.priority,
                    "acceptance_criteria": wi.acceptance_criteria,
                    "due_date": str(wi.due_date) if wi.due_date else None,
                    "completion_percentage": wi.completion_percentage,
                }
                for wi in work_items
            ],
            "requirements": [
                {
                    "id": str(r.id),
                    "title": r.title,
                    "type": r.requirement_kind,
                    "status": r.status,
                    "priority": r.priority,
                    "acceptance_criteria": r.acceptance_criteria,
                }
                for r in requirements
            ],
            "sprints": [
                {
                    "id": str(s.id),
                    "name": s.name,
                    "status": s.status,
                    "start_date": str(s.start_date) if s.start_date else None,
                    "end_date": str(s.end_date) if s.end_date else None,
                }
                for s in sprints
            ],
            "statistics": {
                "work_item_count": len(work_items),
                "requirement_count": len(requirements),
                "sprint_count": len(sprints),
                "work_item_status_counts": status_counts,
                "requirement_status_counts": req_status_counts,
            },
        }
        # Learned constraints (K01): human rejection feedback as hard rules.
        ctx["learned_constraints"] = await get_context_constraints(db, project_id)
        return ctx

# Module-level singleton
ai_context_manager = AIContextManager()
