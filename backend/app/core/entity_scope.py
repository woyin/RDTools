"""Resolve polymorphic entities to their project security scope."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.legacy_id_map import LegacyIdMap
from app.models.project import Project
from app.models.release import Release
from app.models.sprint import Sprint
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem

_DIRECT_PROJECT_MODELS = {
    "release": Release,
    "sprint": Sprint,
    "test_case": TestCase,
    "test_run": TestRun,
    "work_item": WorkItem,
}

# Entity types merged into work items whose historical ids only resolve
# through legacy_id_map (JR-M08: requirement, JR-M06: issue).
_LEGACY_WORK_ITEM_ENTITIES = ("requirement", "issue")


async def resolve_entity_project_id(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> uuid.UUID:
    """Resolve a polymorphic entity id to the project that scopes it.

    Unsupported entity types raise 400; supported types with no matching row
    raise 404.
    """
    project_id = await _lookup_entity_project_id(db, entity_type, entity_id)
    if project_id:
        return project_id
    raise HTTPException(status_code=404, detail="关联实体不存在")


async def _lookup_entity_project_id(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> uuid.UUID | None:
    """Return the scoping project id, or None when the entity does not exist."""
    if entity_type == "project":
        return await db.scalar(select(Project.id).where(Project.id == entity_id))
    if entity_type in _LEGACY_WORK_ITEM_ENTITIES:
        return await _legacy_work_item_project_id(db, entity_type, entity_id)
    direct_model = _DIRECT_PROJECT_MODELS.get(entity_type)
    if direct_model is not None:
        return await db.scalar(
            select(direct_model.project_id).where(direct_model.id == entity_id)
        )
    if entity_type == "wiki_page":
        return await db.scalar(
            select(WikiSpace.project_id)
            .join(WikiPage, WikiPage.space_id == WikiSpace.id)
            .where(WikiPage.id == entity_id)
        )
    raise HTTPException(status_code=400, detail="不支持的实体类型")


async def _legacy_work_item_project_id(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> uuid.UUID | None:
    """Resolve a merged requirement/issue id to its work item's project.

    JR-M08 (requirement) / JR-M06 (issue): merged into work items. A pre-merge
    entity id resolves to the merged item's project via legacy_id_map; the
    merged item's own id also resolves directly.
    """
    work_item_id = await db.scalar(select(WorkItem.id).where(WorkItem.id == entity_id))
    if work_item_id is None:
        work_item_id = await db.scalar(
            select(LegacyIdMap.work_item_id).where(
                LegacyIdMap.entity_type == entity_type,
                LegacyIdMap.legacy_id == entity_id,
            )
        )
    if work_item_id is None:
        return None
    return await db.scalar(select(WorkItem.project_id).where(WorkItem.id == work_item_id))
