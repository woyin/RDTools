"""Generic CRUD service to eliminate repetitive boilerplate across RDTools backend."""

from __future__ import annotations

import uuid
from typing import Generic, TypeVar

from fastapi import HTTPException, status
from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

ModelT = TypeVar("ModelT")
CreateSchemaT = TypeVar("CreateSchemaT")
UpdateSchemaT = TypeVar("UpdateSchemaT")


class BaseCRUDService(Generic[ModelT, CreateSchemaT, UpdateSchemaT]):
    """Generic CRUD service providing get / list / create / update / delete / exists.

    Usage::

        service = BaseCRUDService(WorkItem, db)
        item = await service.get(item_id)
        new_item = await service.create(data, reporter_id=user.id)
    """

    def __init__(self, model: type[ModelT], db: AsyncSession) -> None:
        self.model = model
        self.db = db

    async def get(self, id: uuid.UUID) -> ModelT:
        """Get entity by ID or raise 404."""
        result = await self.db.execute(
            select(self.model).where(self.model.id == id)  # type: ignore[attr-defined]
        )
        entity = result.scalar_one_or_none()
        if not entity:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"{self.model.__name__} 不存在",
            )
        return entity

    async def list(
        self,
        project_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 100,
        filters: dict | None = None,
        order_by: str | None = None,
        order_desc: bool = True,
    ) -> tuple[list[ModelT], int]:
        """List entities with optional project filter, pagination, dict filters, and ordering.

        Returns (items, total_count) where total_count ignores pagination.
        """
        query = select(self.model)
        count_query = select(func.count()).select_from(self.model)

        if project_id is not None and hasattr(self.model, "project_id"):
            query = query.where(self.model.project_id == project_id)  # type: ignore[attr-defined]
            count_query = count_query.where(self.model.project_id == project_id)  # type: ignore[attr-defined]

        if filters:
            for field, value in filters.items():
                column = getattr(self.model, field, None)
                if column is not None:
                    query = query.where(column == value)
                    count_query = count_query.where(column == value)

        count_result = await self.db.execute(count_query)
        total = count_result.scalar() or 0

        if order_by:
            column = getattr(self.model, order_by, None)
            if column is not None:
                query = query.order_by(
                    column.desc() if order_desc else column.asc()
                )
        else:
            query = query.order_by(self.model.created_at.desc())  # type: ignore[attr-defined]

        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        items = list(result.scalars().all())
        return items, total

    async def create(
        self, data: CreateSchemaT, **extra_fields: object
    ) -> ModelT:
        """Create a new entity, flush, and refresh."""
        entity = self.model(**data.model_dump(), **extra_fields)  # type: ignore[attr-defined]
        self.db.add(entity)
        await self.db.flush()
        await self.db.refresh(entity)
        return entity

    async def update(self, id: uuid.UUID, data: UpdateSchemaT) -> ModelT:
        """Update entity by ID with partial data, flush, and refresh."""
        entity = await self.get(id)
        update_data = data.model_dump(exclude_unset=True)  # type: ignore[attr-defined]
        for field, value in update_data.items():
            setattr(entity, field, value)
        await self.db.flush()
        await self.db.refresh(entity)
        return entity

    async def delete(self, id: uuid.UUID) -> None:
        """Delete entity by ID and flush."""
        entity = await self.get(id)
        await self.db.delete(entity)
        await self.db.flush()

    async def exists(self, id: uuid.UUID) -> bool:
        """Check existence by ID without loading the row or raising 404.

        Uses ``SELECT 1 ... LIMIT 1`` so the database can short-circuit and we
        avoid hydrating the full entity.
        """
        result = await self.db.execute(
            select(literal(1))
            .where(self.model.id == id)  # type: ignore[attr-defined]
            .limit(1)
        )
        return result.scalar_one_or_none() is not None


def crud_service(
    model: type[ModelT],
    db_session: AsyncSession,
) -> BaseCRUDService[ModelT, object, object]:
    """Convenience factory for BaseCRUDService.

    Usage::

        service = crud_service(WorkItem, db)
        await service.list(project_id=pid)
    """
    return BaseCRUDService(model, db_session)


def not_found_error(entity_name: str = "资源") -> HTTPException:
    """Create a consistent 404 error response.

    Usage::

        raise not_found_error("WorkItem")
    """
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"{entity_name} 不存在",
    )
