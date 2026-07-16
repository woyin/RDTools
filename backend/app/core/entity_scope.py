"""Resolve polymorphic entities to their project security scope."""

from __future__ import annotations

import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.models.project import Project
from app.models.release import Release
from app.models.requirement import Requirement
from app.models.sprint import Sprint
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem

_DIRECT_PROJECT_MODELS = {
    "issue": Issue,
    "release": Release,
    "requirement": Requirement,
    "sprint": Sprint,
    "test_case": TestCase,
    "test_run": TestRun,
    "work_item": WorkItem,
}


async def resolve_entity_project_id(
    db: AsyncSession, entity_type: str, entity_id: uuid.UUID
) -> uuid.UUID:
    if entity_type == "project":
        exists = await db.scalar(select(Project.id).where(Project.id == entity_id))
        if exists:
            return entity_id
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
