"""Tests for polymorphic entity -> project security scope resolution."""

import uuid

import pytest
from fastapi import HTTPException

from app.core.entity_scope import resolve_entity_project_id
from app.models.work_item import WorkItem


@pytest.mark.asyncio
async def test_project_returns_own_id(db_session, seed_project):
    result = await resolve_entity_project_id(db_session, "project", seed_project.id)
    assert result == seed_project.id


@pytest.mark.asyncio
async def test_work_item_resolves_to_project(db_session, seed_project):
    item_id = uuid.uuid4()
    item = WorkItem(id=item_id, project_id=seed_project.id, title="t", type="task", status="open")
    db_session.add(item)
    await db_session.flush()
    result = await resolve_entity_project_id(db_session, "work_item", item_id)
    assert result == seed_project.id


@pytest.mark.asyncio
async def test_missing_project_raises_404(db_session):
    with pytest.raises(HTTPException) as excinfo:
        await resolve_entity_project_id(db_session, "project", uuid.uuid4())
    assert excinfo.value.status_code == 404


@pytest.mark.asyncio
async def test_missing_work_item_raises_404(db_session):
    with pytest.raises(HTTPException) as excinfo:
        await resolve_entity_project_id(db_session, "work_item", uuid.uuid4())
    assert excinfo.value.status_code == 404


@pytest.mark.asyncio
async def test_unsupported_entity_type_raises_400(db_session):
    with pytest.raises(HTTPException) as excinfo:
        await resolve_entity_project_id(db_session, "unknown_type", uuid.uuid4())
    assert excinfo.value.status_code == 400
