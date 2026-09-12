"""Shared CRUD helpers for MCP tool implementations.

All tool modules use these helpers to format responses and perform
standard create/read/update/delete operations against SQLAlchemy models.
"""

import json
import uuid
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload, selectinload

from app.core.database import Base
from app.core.observability.logging import get_logger

logger = get_logger("mcp_server.tools")

T = TypeVar("T", bound=Base)


def _collection_options(model: type[T]) -> list:
    """Build selectinload options for all collection relationships on a model."""
    mapper = model.__mapper__
    return [
        selectinload(getattr(model, rel.key))
        for rel in mapper.relationships
        if rel.direction.name == "ONETOMANY"
    ]


def current_principal():
    """The MCP caller as a governed WorkItemPrincipal (or None unauthenticated)."""
    from mcp_server.session import get_current_user

    from app.work_items.access import WorkItemPrincipal

    user = get_current_user()
    return WorkItemPrincipal.from_request(user) if user is not None else None


def _scope_restricted_clause(model):
    """WHERE clause restricting a project-scoped model to the caller's scope.

    Returns None when the identity has no scope restriction or the model has
    no project column — the clause must exist before any LIMIT is applied.
    """
    import uuid as _uuid

    principal = current_principal()
    if principal is None or not principal.scopes.restricts_projects():
        return None
    if not hasattr(model, "project_id"):
        return None
    project_ids = []
    for raw in principal.scopes.projects:
        try:
            project_ids.append(_uuid.UUID(raw))
        except ValueError:
            continue
    return model.project_id.in_(project_ids)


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


_NOLOAD = [noload("*")]


async def get_entity_or_error(
    db: AsyncSession,
    model: type[T],
    entity_id: uuid.UUID,
    *,
    readonly: bool = False,
) -> tuple[T | None, str | None]:
    stmt = select(model)
    if readonly:
        stmt = stmt.options(*_NOLOAD)
    stmt = stmt.where(model.id == entity_id)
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
    where_clauses = [
        getattr(model, key) == value
        for key, value in filters.items()
        if value is not None and hasattr(model, key)
    ]
    # API-key scope restriction applies to every project-scoped listing
    # before pagination — out-of-scope rows vanish from items AND total.
    scope_clause = _scope_restricted_clause(model)
    if scope_clause is not None:
        where_clauses.append(scope_clause)

    count_stmt = select(func.count()).select_from(model)
    for clause in where_clauses:
        count_stmt = count_stmt.where(clause)
    total = (await db.execute(count_stmt)).scalar() or 0

    data_stmt = select(model).options(noload("*"))
    for clause in where_clauses:
        data_stmt = data_stmt.where(clause)
    data_stmt = data_stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(data_stmt)
    items = result.scalars().all()
    data = [response_schema.model_validate(item).model_dump() for item in items]
    return format_list(data, page=page, total=total)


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
    entity_id = instance.id
    logger.info("MCP tool created %s: %s", model.__name__, entity_id)
    opts = _collection_options(model)
    result = await db.execute(
        select(model).options(*opts).where(model.id == entity_id)
    )
    instance = result.scalar_one()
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
    updated_fields = [k for k, v in data.items() if v is not None]
    logger.info("MCP tool updating %s %s: fields=%s", model.__name__, entity_id, updated_fields)
    for key, value in data.items():
        if value is not None:
            setattr(item, key, value)
    await db.flush()
    opts = _collection_options(model)
    result = await db.execute(
        select(model).options(*opts).where(model.id == entity_id)
    )
    item = result.scalar_one()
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
    logger.info("MCP tool deleted %s: %s", model.__name__, entity_id)
    return format_confirmation(model.__name__, str(entity_id), "删除")
