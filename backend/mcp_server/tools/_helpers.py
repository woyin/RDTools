"""Shared CRUD helpers for MCP tool implementations.

All tool modules use these helpers to format responses and perform
standard create/read/update/delete operations against SQLAlchemy models.
"""

import json
import uuid
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base

T = TypeVar("T", bound=Base)


def format_list(items: list[dict], page: int, total: int) -> str:
    return json.dumps(
        {"items": items, "page": page, "page_size": len(items), "total": total},
        ensure_ascii=False,
        default=str,
    )


def format_item(entity_type: str, data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def format_confirmation(entity_type: str, identifier: str, action: str) -> str:
    return f"已{action} {entity_type}: {identifier}"


def format_error(message: str, field: str | None = None, value: str | None = None) -> str:
    parts = [f"错误：{message}"]
    if field:
        parts.append(f" (字段: {field}")
        if value:
            parts.append(f", 值: {value}")
        parts.append(")")
    return "".join(parts)


def parse_filters(filters: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in filters.items() if v is not None}


async def get_entity_or_error(
    db: AsyncSession, model: type[T], entity_id: uuid.UUID
) -> tuple[T | None, str | None]:
    stmt = select(model).where(model.id == entity_id)
    result = await db.execute(stmt)
    item = result.scalar_one_or_none()
    if item is None:
        return None, format_error(f"未找到 {model.__name__}", "id", str(entity_id))
    return item, None


async def list_with_filters(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    filters: dict[str, Any],
    page: int = 1,
    page_size: int = 20,
) -> str:
    stmt = select(model)
    for key, value in filters.items():
        if value is not None and hasattr(model, key):
            stmt = stmt.where(getattr(model, key) == value)
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(stmt)
    items = result.scalars().all()
    data = [response_schema.model_validate(item).model_dump() for item in items]
    return format_list(data, page=page, total=len(data))


async def create_and_respond(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    data: dict,
    identifier_field: str = "key",
) -> str:
    instance = model(**data)
    db.add(instance)
    await db.flush()
    await db.refresh(instance)
    resp = response_schema.model_validate(instance).model_dump()
    identifier = str(getattr(instance, identifier_field, instance.id))
    return (
        format_confirmation(model.__name__, identifier, "创建")
        + "\n"
        + json.dumps(resp, ensure_ascii=False, default=str)
    )


async def update_and_respond(
    db: AsyncSession,
    model: type[T],
    response_schema: type[BaseModel],
    entity_id: uuid.UUID,
    data: dict[str, Any],
) -> str:
    item, error = await get_entity_or_error(db, model, entity_id)
    if error:
        return error
    for key, value in data.items():
        if value is not None:
            setattr(item, key, value)
    await db.flush()
    await db.refresh(item)
    resp = response_schema.model_validate(item).model_dump()
    return (
        format_confirmation(model.__name__, str(entity_id), "更新")
        + "\n"
        + json.dumps(resp, ensure_ascii=False, default=str)
    )


async def delete_and_respond(
    db: AsyncSession,
    model: type[T],
    entity_id: uuid.UUID,
) -> str:
    item, error = await get_entity_or_error(db, model, entity_id)
    if error:
        return error
    await db.delete(item)
    await db.flush()
    return format_confirmation(model.__name__, str(entity_id), "删除")
