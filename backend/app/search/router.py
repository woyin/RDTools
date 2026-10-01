"""Global search router — delegates to search service."""

import json
import uuid
import re

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.schemas import NLQueryRequest, SuggestFiltersRequest, ExplainResultsRequest
from app.ai.service import AIService, get_ai_service
from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import ensure_project_permission
from app.models.permission import PermissionAction, PermissionResource
from app.models.user import User
from app.models.project import Project
from app.models.work_item import WorkItem
from app.search.rql import RqlError, compile_rql, parse
from app.search.rql.fields import (
    RQL_FIELDS,
    RQL_FUNCTIONS,
    SUGGEST_VALUES,
)
from app.search.schemas import RqlSearchRequest, RqlSearchResponse, SearchResponse
from app.search.service import global_search, quick_search
from app.work_items.queries import attach_sprint_info
from app.work_items.schemas import WorkItemResponse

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


@router.post("/work-items", response_model=RqlSearchResponse)
async def rql_search_work_items(
    data: RqlSearchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U05: RQL 查询工作事项（强制附加可见项目范围）。

    语法错误返回 400，detail 为 ``{message, position}``。
    """
    try:
        query = parse(data.rql)
        stmt = compile_rql(query, current_user)
    except RqlError as exc:
        raise HTTPException(
            status_code=400,
            detail={"message": exc.message, "position": exc.position},
        ) from None
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    if total is None:
        total = 0
    offset = (data.page - 1) * data.page_size
    rows = (
        (await db.execute(stmt.offset(offset).limit(data.page_size))).scalars().all()
    )
    items = [WorkItemResponse.model_validate(row) for row in rows]
    await attach_sprint_info(db, items)
    return RqlSearchResponse(rql=data.rql, total=total, page=data.page, page_size=data.page_size, items=items)


class RqlExportRequest(BaseModel):
    """JR-U06: CSV export body for a saved/shared RQL query."""

    rql: str


_RQL_EXPORT_LIMIT = 10000


@router.post("/work-items/export")
async def rql_search_export(
    data: RqlExportRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """JR-U06: export the current RQL query as CSV (visibility enforced)."""
    try:
        query = parse(data.rql)
        stmt = compile_rql(query, current_user)
    except RqlError as exc:
        raise HTTPException(
            status_code=400,
            detail={"message": exc.message, "position": exc.position},
        ) from exc
    stmt = stmt.limit(_RQL_EXPORT_LIMIT)
    result = await db.execute(stmt)
    items = result.scalars().all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["key", "title", "type", "status", "priority",
                     "story_points", "created_at", "updated_at"])
    for wi in items:
        writer.writerow([
            wi.key,
            wi.title,
            wi.type,
            wi.status,
            wi.priority or "",
            "" if wi.story_points is None else wi.story_points,
            wi.created_at.isoformat() if wi.created_at else "",
            wi.updated_at.isoformat() if wi.updated_at else "",
        ])
    output.seek(0)
    filename = f"work_items_search_{datetime.now().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/rql/suggest")
async def rql_suggest(
    q: str = Query("", max_length=100, description="字段名前缀"),
    field: str | None = Query(None, max_length=100, description="给定字段时返回其候选值"),
    current_user: User = Depends(get_current_user),
):
    """JR-U05: RQL 补全 —— 字段名与字段候选值。"""
    if field is not None:
        values = list(SUGGEST_VALUES.get(field, ()))
        if field in ("assignee", "reporter", "sprint", "created", "updated", "due", "text"):
            values.extend(RQL_FUNCTIONS)
        prefix = q.strip().lower()
        matched = [v for v in values if prefix in v.lower()] if prefix else values
        return {"field": field, "suggestions": matched}
    prefix = q.strip().lower()
    matched = [f for f in RQL_FIELDS if f.lower().startswith(prefix)] if prefix else list(RQL_FIELDS)
    return {"field": None, "suggestions": matched}


@router.post("/nl-query")
async def nl_query(
    data: NLQueryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    ai_service: AIService = Depends(get_ai_service),
):
    """Convert natural language to validated, project-scoped RQL results."""
    from app.ai.features import ensure_ai_feature_enabled
    from app.ai.providers.base import AIUsageContext, bind_usage_context
    from app.work_items.access import WorkItemPrincipal

    if data.project_id is None:
        raise HTTPException(status_code=422, detail="自然语言搜索需要项目范围")
    project_id = data.project_id
    WorkItemPrincipal.from_request(current_user)._ensure_scope_allows_project(project_id)
    await ensure_project_permission(
        db, current_user, project_id,
        PermissionResource.work_items, PermissionAction.view,
    )
    await ensure_ai_feature_enabled(db, project_id, "search.semantic")
    usage_context = AIUsageContext(
        project_id=project_id,
        user_id=current_user.id,
        task_type="natural_language_search",
        feature_id="search.semantic",
        model_name=getattr(ai_service.provider, "model", None),
        prompt_version="natural-language-rql.v1",
    )
    scoped_service = AIService(
        provider=bind_usage_context(ai_service.provider, usage_context),
        usage_context=usage_context,
    )
    field_guide = (
        f"字段：{', '.join(RQL_FIELDS)}；可排序字段：{', '.join(('type', 'status', 'priority', 'resolution', 'storyPoints', 'requirementKind', 'created', 'updated', 'due'))}。"
        "运算符：= != ~ !~ > >= < <= IN NOT IN IS EMPTY IS NOT EMPTY；逻辑：AND OR NOT、括号；排序：ORDER BY 字段 ASC|DESC。"
    )
    result = await scoped_service.parse_nl_query(data.query, field_guide)
    rql = result.get("rql") if isinstance(result, dict) else None
    if not isinstance(rql, str) or not rql.strip():
        raise HTTPException(status_code=422, detail={"code": "ai_query_not_expressible"})
    project_key = await db.scalar(select(Project.key).where(Project.id == project_id))
    if project_key is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    order_by = re.search(r"\s+ORDER\s+BY\s+", rql, flags=re.IGNORECASE)
    if order_by:
        where_clause = rql[:order_by.start()].strip()
        order_clause = rql[order_by.start():].strip()
        rql = f"({where_clause}) AND project = '{project_key}' {order_clause}"
    else:
        rql = f"({rql.strip()}) AND project = '{project_key}'"
    try:
        query = parse(rql)
        stmt = compile_rql(query, current_user).where(WorkItem.project_id == project_id)
    except RqlError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "ai_invalid_rql", "message": exc.message, "position": exc.position},
        ) from None
    total = await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = (await db.execute(stmt.limit(50))).scalars().all()
    items = [WorkItemResponse.model_validate(row) for row in rows]
    await attach_sprint_info(db, items)
    confidence = result.get("confidence")
    if not isinstance(confidence, int | float) or isinstance(confidence, bool):
        confidence = None
    else:
        confidence = max(0.0, min(float(confidence), 1.0))
    return {"status": "success", "data": {
        "rql": rql,
        "explanation": result.get("explanation"),
        "confidence": confidence,
        "total": total,
        "items": items,
    }}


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
