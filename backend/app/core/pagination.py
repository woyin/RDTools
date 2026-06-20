"""Standardized pagination utilities for all list endpoints.

Provides consistent pagination across the API with support for:
- Offset-based pagination (default)
- Cursor-based pagination (for large datasets)
- Standard response format with metadata
"""

from __future__ import annotations

import math
from typing import Any, Generic, TypeVar

from fastapi import Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

T = TypeVar("T")


class PaginationParams(BaseModel):
    """Standard pagination query parameters."""
    page: int = Field(1, ge=1, description="Page number (1-indexed)")
    page_size: int = Field(50, ge=1, le=200, description="Items per page")
    sort_by: str | None = Field(None, description="Field to sort by")
    sort_order: str = Field("desc", pattern="^(asc|desc)$", description="Sort order")

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


class PaginationMeta(BaseModel):
    """Pagination metadata included in all paginated responses."""
    page: int
    page_size: int
    total_items: int
    total_pages: int
    has_next: bool
    has_prev: bool
    next_page: int | None = None
    prev_page: int | None = None


class PaginatedResponse(BaseModel, Generic[T]):
    """Standard paginated response wrapper."""
    items: list[T]
    meta: PaginationMeta


def build_pagination_meta(params: PaginationParams, total_items: int) -> PaginationMeta:
    """Build pagination metadata from params and total count."""
    total_pages = max(1, math.ceil(total_items / params.page_size))
    has_next = params.page < total_pages
    has_prev = params.page > 1

    return PaginationMeta(
        page=params.page,
        page_size=params.page_size,
        total_items=total_items,
        total_pages=total_pages,
        has_next=has_next,
        has_prev=has_prev,
        next_page=params.page + 1 if has_next else None,
        prev_page=params.page - 1 if has_prev else None,
    )


async def paginate_query(
    db: AsyncSession,
    query: Select,
    params: PaginationParams,
) -> tuple[list[Any], PaginationMeta]:
    """Execute a paginated query and return results with metadata.

    Args:
        db: Database session
        query: SQLAlchemy select query (without limit/offset)
        params: Pagination parameters

    Returns:
        Tuple of (results, pagination_meta)
    """
    # Get total count
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total_items = total_result.scalar() or 0

    # Apply pagination
    paginated_query = query.offset(params.offset).limit(params.limit)
    result = await db.execute(paginated_query)
    items = list(result.scalars().all())

    meta = build_pagination_meta(params, total_items)
    return items, meta


def get_pagination_params(
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=200, description="Items per page"),
    sort_by: str | None = Query(None, description="Sort field"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="Sort order"),
) -> PaginationParams:
    """FastAPI dependency for pagination parameters.

    Usage in router:
        @router.get("/items")
        async def list_items(pagination: PaginationParams = Depends(get_pagination_params)):
            ...
    """
    return PaginationParams(
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )
