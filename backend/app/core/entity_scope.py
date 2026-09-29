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
    if entity_type == "project":
        exists = await db.scalar(select(Project.id).where(Project.id == entity_id))
        if exists:
            return entity_id
    elif entity_type in _LEGACY_WORK_ITEM_ENTITIES:
        # JR-M08 (requirement) / JR-M06 (issue): merged into work items. A
        # pre-merge entity id resolves to the merged item's project via
        # legacy_id_map; the merged item's own id also resolves directly.
        work_item_id = await db.scalar(
            select(WorkItem.id).where(WorkItem.id == entity_id)
        )
        if work_item_id is None:
            work_item_id = await db.scalar(
                select(LegacyIdMap.work_item_id).where(
                    LegacyIdMap.entity_type == entity_type,
                    LegacyIdMap.legacy_id == entity_id,
                )
            )
        if work_item_id is not None:
            project_id = await db.scalar(
                select(WorkItem.project_id).where(WorkItem.id == work_item_id)
            )
            if project_id:
                return project_id
    elif model := _DIRECT_PROJECT_MODELS.get(entity_type):
        project_id = await db.scalar(select(model.project_id).where(model.id == entity_id))
        if project_id:
            return project_id
    elif entity_type == "wiki_page":
        project_id = await db.scalar(
            select(WikiSpace.project_id)
            .join(WikiPage, WikiPage.space_id == WikiSpace.id)
            .where(WikiPage.id == entity_id)
        )
        if project_id:
            return project_id
    else:
        raise HTTPException(status_code=400, detail="不支持的实体类型")
    raise HTTPException(status_code=404, detail="关联实体不存在")
