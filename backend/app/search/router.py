"""Global search router — cross-entity full-text search."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.comment import Comment
from app.models.issue import Issue
from app.models.requirement import Requirement
from app.models.user import User
from app.models.wiki import WikiPage
from app.models.work_item import WorkItem
from app.search.schemas import SearchResponse, SearchResultItem

router = APIRouter(prefix="/search", tags=["search"])

_ALL_TYPES = {"work_item", "requirement", "wiki_page", "issue", "comment"}


def _snippet(text: str | None, query: str, max_len: int = 200) -> str | None:
    """Extract a snippet around the first match of query in text."""
    if not text:
        return None
    lower_text = text.lower()
    lower_q = query.lower()
    idx = lower_text.find(lower_q)
    if idx == -1:
        return text[:max_len] + ("..." if len(text) > max_len else "")
    start = max(0, idx - 60)
    end = min(len(text), idx + len(query) + 140)
    snippet = text[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(text):
        snippet = snippet + "..."
    return snippet


@router.get("", response_model=SearchResponse)
async def global_search(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    entity_types: str | None = Query(None, description="实体类型，逗号分隔"),
    project_id: uuid.UUID | None = Query(None, description="项目ID过滤"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Global full-text search across work items, requirements, wiki pages, issues, and comments.

    Supports entity type filtering and project scoping.
    """
    types = set(entity_types.split(",")) if entity_types else _ALL_TYPES
    types = types & _ALL_TYPES  # only valid types

    all_results: list[SearchResultItem] = []
    pattern = f"%{q}%"

    # --- Work Items ---
    if "work_item" in types:
        wi_query = select(WorkItem).where(
            or_(
                WorkItem.title.ilike(pattern),
                WorkItem.description.ilike(pattern),
                WorkItem.acceptance_criteria.ilike(pattern),
            )
        )
        if project_id:
            wi_query = wi_query.where(WorkItem.project_id == project_id)
        wi_query = wi_query.order_by(WorkItem.updated_at.desc()).limit(limit)
        wi_result = await db.execute(wi_query)
        for wi in wi_result.scalars().all():
            # Score: title match > description match
            score = 2.0 if q.lower() in wi.title.lower() else 1.0
            all_results.append(SearchResultItem(
                entity_type="work_item",
                entity_id=wi.id,
                title=wi.title,
                snippet=_snippet(wi.description, q),
                project_id=wi.project_id,
                status=wi.status,
                updated_at=wi.updated_at,
                score=score,
            ))

    # --- Requirements ---
    if "requirement" in types:
        req_query = select(Requirement).where(
            or_(
                Requirement.title.ilike(pattern),
                Requirement.description.ilike(pattern),
            )
        )
        if project_id:
            req_query = req_query.where(Requirement.project_id == project_id)
        req_query = req_query.order_by(Requirement.updated_at.desc()).limit(limit)
        req_result = await db.execute(req_query)
        for req in req_result.scalars().all():
            score = 2.0 if q.lower() in req.title.lower() else 1.0
            all_results.append(SearchResultItem(
                entity_type="requirement",
                entity_id=req.id,
                title=req.title,
                snippet=_snippet(req.description, q),
                project_id=req.project_id,
                status=req.status if hasattr(req, "status") else None,
                updated_at=req.updated_at,
                score=score,
            ))

    # --- Wiki Pages ---
    if "wiki_page" in types:
        wp_query = select(WikiPage).where(
            or_(
                WikiPage.title.ilike(pattern),
                WikiPage.content.ilike(pattern),
            )
        )
        wp_query = wp_query.order_by(WikiPage.updated_at.desc()).limit(limit)
        wp_result = await db.execute(wp_query)
        for wp in wp_result.scalars().all():
            score = 2.0 if q.lower() in wp.title.lower() else 1.0
            all_results.append(SearchResultItem(
                entity_type="wiki_page",
                entity_id=wp.id,
                title=wp.title,
                snippet=_snippet(wp.content, q),
                project_id=None,
                status=None,
                updated_at=wp.updated_at,
                score=score,
            ))

    # --- Issues ---
    if "issue" in types:
        issue_query = select(Issue).where(
            or_(
                Issue.summary.ilike(pattern),
                Issue.description.ilike(pattern),
            )
        )
        if project_id:
            issue_query = issue_query.where(Issue.project_id == project_id)
        issue_query = issue_query.order_by(Issue.updated_at.desc()).limit(limit)
        issue_result = await db.execute(issue_query)
        for iss in issue_result.scalars().all():
            score = 2.0 if q.lower() in iss.summary.lower() else 1.0
            all_results.append(SearchResultItem(
                entity_type="issue",
                entity_id=iss.id,
                title=iss.summary,
                snippet=_snippet(iss.description, q),
                project_id=iss.project_id,
                status=iss.status,
                updated_at=iss.updated_at,
                score=score,
            ))

    # --- Comments ---
    if "comment" in types:
        cmt_query = select(Comment).where(
            Comment.content.ilike(pattern)
        )
        cmt_query = cmt_query.order_by(Comment.created_at.desc()).limit(limit)
        cmt_result = await db.execute(cmt_query)
        for cmt in cmt_result.scalars().all():
            all_results.append(SearchResultItem(
                entity_type="comment",
                entity_id=cmt.id,
                title=f"评论 on {cmt.entity_type}",
                snippet=_snippet(cmt.content, q),
                project_id=None,
                status=None,
                updated_at=cmt.created_at,
                score=1.0,
            ))

    # Sort by score desc, then updated_at desc
    all_results.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)

    total = len(all_results)
    paginated = all_results[offset:offset + limit]

    return SearchResponse(query=q, total=total, results=paginated)


@router.get("/quick", response_model=list[SearchResultItem])
async def quick_search(
    q: str = Query(..., min_length=1, description="搜索关键词"),
    limit: int = Query(10, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Quick search — returns top results across all entities for command palette (Cmd+K).
    Optimized for speed with lower limits.
    """
    pattern = f"%{q}%"
    results: list[SearchResultItem] = []

    # Work items (top 5)
    wi_result = await db.execute(
        select(WorkItem)
        .where(WorkItem.title.ilike(pattern))
        .order_by(WorkItem.updated_at.desc())
        .limit(5)
    )
    for wi in wi_result.scalars().all():
        results.append(SearchResultItem(
            entity_type="work_item",
            entity_id=wi.id,
            title=wi.title,
            snippet=None,
            project_id=wi.project_id,
            status=wi.status,
            updated_at=wi.updated_at,
            score=2.0,
        ))

    # Requirements (top 3)
    req_result = await db.execute(
        select(Requirement)
        .where(Requirement.title.ilike(pattern))
        .order_by(Requirement.updated_at.desc())
        .limit(3)
    )
    for req in req_result.scalars().all():
        results.append(SearchResultItem(
            entity_type="requirement",
            entity_id=req.id,
            title=req.title,
            snippet=None,
            project_id=req.project_id,
            status=req.status if hasattr(req, "status") else None,
            updated_at=req.updated_at,
            score=2.0,
        ))

    # Wiki pages (top 3)
    wp_result = await db.execute(
        select(WikiPage)
        .where(WikiPage.title.ilike(pattern))
        .order_by(WikiPage.updated_at.desc())
        .limit(3)
    )
    for wp in wp_result.scalars().all():
        results.append(SearchResultItem(
            entity_type="wiki_page",
            entity_id=wp.id,
            title=wp.title,
            snippet=None,
            project_id=None,
            status=None,
            updated_at=wp.updated_at,
            score=2.0,
        ))

    results.sort(key=lambda r: r.updated_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return results[:limit]
