"""Global search router — delegates to search service."""

import json
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import NLQueryRequest, SuggestFiltersRequest, ExplainResultsRequest
from app.ai.service import AIService
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.search.schemas import SearchResponse
from app.search.service import global_search, quick_search

router = APIRouter(prefix="/search", tags=["search"])


@router.get("/", response_model=SearchResponse)
async def search_endpoint(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    entity_types: str | None = Query(None, description="实体类型，逗号分隔"),
    project_id: uuid.UUID = Query(..., description="项目ID过滤"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    search_type: str = Query("keyword", description="搜索类型: keyword, semantic, hybrid"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Global full-text search across work items, requirements, wiki pages, defects (bug-type work items), and comments."""
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.analytics, PermissionAction.view,
    )
    types = set(entity_types.split(",")) if entity_types else None
    results, total, retrieval_mode = await global_search(db, q, types, project_id, limit, search_type)
    paginated = results[offset:offset + limit]
    return SearchResponse(query=q, total=total, results=paginated, retrieval_mode=retrieval_mode)


@router.get("/quick")
async def quick_search_endpoint(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    project_id: uuid.UUID = Query(..., description="项目ID过滤"),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Quick search for command palette (Cmd+K). Title-only, fast."""
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.analytics, PermissionAction.view,
    )
    return await quick_search(db, q, project_id, limit)


@router.post("/nl-query")
async def nl_query(
    data: NLQueryRequest,
    current_user: User = Depends(get_current_user),
):
    """Parse natural language into structured query filters using AI."""
    service = AIService()
    result = await service.parse_nl_query(data.query)
    return {"status": "success", "data": result}


@router.post("/suggest-filters")
async def suggest_filters(
    data: SuggestFiltersRequest,
    current_user: User = Depends(get_current_user),
):
    """AI-powered filter suggestions based on query context."""
    service = AIService()
    result = await service.suggest_filters(data.query_context)
    return {"status": "success", "data": result}


@router.post("/explain-results")
async def explain_results(
    data: ExplainResultsRequest,
    current_user: User = Depends(get_current_user),
):
    """AI explanation of search results in natural language."""
    service = AIService()
    results_json = json.dumps(data.results, ensure_ascii=False, default=str)
    result = await service.explain_search_results(data.query, results_json)
    return {"status": "success", "data": result}
