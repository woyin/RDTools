"""Global search router — delegates to search service."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.search.schemas import SearchResponse
from app.search.service import global_search, quick_search

router = APIRouter(prefix="/search", tags=["search"])


@router.get("", response_model=SearchResponse)
async def search_endpoint(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    entity_types: str | None = Query(None, description="实体类型，逗号分隔"),
    project_id: uuid.UUID | None = Query(None, description="项目ID过滤"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Global full-text search across work items, requirements, wiki pages, issues, and comments."""
    types = set(entity_types.split(",")) if entity_types else None
    results, total = await global_search(db, q, types, project_id, limit)
    paginated = results[offset:offset + limit]
    return SearchResponse(query=q, total=total, results=paginated)


@router.get("/quick")
async def quick_search_endpoint(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Quick search for command palette (Cmd+K). Title-only, fast."""
    return await quick_search(db, q, limit)
