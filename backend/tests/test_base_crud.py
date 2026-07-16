"""Tests for BaseCRUDService."""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.base_crud import BaseCRUDService, crud_service
from app.core.types import GUID


class SampleBase(DeclarativeBase):
    pass


class SampleEntity(SampleBase):
    __tablename__ = "test_entities"
    id: Mapped[uuid.UUID] = mapped_column(GUID, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    value: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class SampleCreate(BaseModel):
    name: str
    value: int = 0


class SampleUpdate(BaseModel):
    name: str | None = None
    value: int | None = None


@pytest_asyncio.fixture
async def test_db():
    engine = create_async_engine("sqlite+aiosqlite://", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(SampleBase.metadata.create_all)
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_crud_create(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    entity = await service.create(SampleCreate(name="Test", value=42))
    assert entity.id is not None
    assert entity.name == "Test"
    assert entity.value == 42


@pytest.mark.asyncio
async def test_crud_get_not_found(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    with pytest.raises(HTTPException) as exc:
        await service.get(uuid.uuid4())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_crud_create_and_get(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    created = await service.create(SampleCreate(name="Test", value=10))
    fetched = await service.get(created.id)
    assert fetched.id == created.id
    assert fetched.name == "Test"


@pytest.mark.asyncio
async def test_crud_update(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    created = await service.create(SampleCreate(name="Original", value=1))
    updated = await service.update(created.id, SampleUpdate(name="Updated"))
    assert updated.name == "Updated"
    assert updated.value == 1  # unchanged


@pytest.mark.asyncio
async def test_crud_delete(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    created = await service.create(SampleCreate(name="ToDelete"))
    await service.delete(created.id)
    with pytest.raises(HTTPException):
        await service.get(created.id)


@pytest.mark.asyncio
async def test_crud_list(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    await service.create(SampleCreate(name="A"))
    await service.create(SampleCreate(name="B"))
    items, total = await service.list()
    assert total == 2
    assert len(items) == 2


@pytest.mark.asyncio
async def test_crud_list_with_filters(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    await service.create(SampleCreate(name="A", value=1))
    await service.create(SampleCreate(name="B", value=2))
    items, total = await service.list(filters={"value": 1})
    assert total == 1
    assert items[0].name == "A"


@pytest.mark.asyncio
async def test_crud_exists(test_db):
    service = BaseCRUDService[SampleEntity, SampleCreate, SampleUpdate](SampleEntity, test_db)
    created = await service.create(SampleCreate(name="Exists"))
    assert await service.exists(created.id) is True
    assert await service.exists(uuid.uuid4()) is False


@pytest.mark.asyncio
async def test_crud_service_factory(test_db):
    service = crud_service(SampleEntity, test_db)
    assert isinstance(service, BaseCRUDService)
