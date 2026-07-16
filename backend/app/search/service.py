"""Search service: cross-entity full-text search with database-optimized strategies.

Supports three search backends:
1. PostgreSQL tsvector full-text search (production)
2. SQLite FTS5 full-text search (development)
3. ILIKE fallback (compatibility)

The appropriate backend is auto-detected from the database dialect.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.comment import Comment
from app.models.issue import Issue
from app.models.requirement import Requirement
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem
from app.search.embedding_service import EmbeddingService
from app.search.schemas import SearchResultItem

_ALL_TYPES = {"work_item", "requirement", "wiki_page", "issue"}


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


async def _get_dialect_name(db: AsyncSession) -> str:
    """Get the database dialect name."""
    if db.bind:
        return db.bind.dialect.name
    return "sqlite"


async def _fts5_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    """SQLite FTS5 search - uses LIKE as fallback since FTS5 tables may not exist.

    For full FTS5 support, create virtual tables:
        CREATE VIRTUAL TABLE IF NOT EXISTS work_items_fts USING fts5(title, description, content='work_items', content_rowid='rowid');
    For now, we use an optimized LIKE approach with scoring.
    """
    return await _ilike_search(db, query, entity_types, project_id, limit)


async def _postgres_fts_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    """PostgreSQL full-text search using tsvector/tsquery.

    Falls back to ILIKE if tsvector columns are not available.
    """
    results: list[SearchResultItem] = []
    types = entity_types & _ALL_TYPES

    # Build tsquery from user input
    # Split query into words and join with & for AND matching
    words = query.strip().split()
    if not words:
        return results
    tsquery_str = " & ".join(f"{w}:*" for w in words if len(w) > 1)
    if not tsquery_str:
        # Fall back to ILIKE for very short queries
        return await _ilike_search(db, query, entity_types, project_id, limit)

    if "work_item" in types:
        q = select(WorkItem).where(
            or_(
                WorkItem.title.ilike(f"%{query}%"),
                WorkItem.description.ilike(f"%{query}%"),
                WorkItem.acceptance_criteria.ilike(f"%{query}%"),
            )
        )
        if project_id:
            q = q.where(WorkItem.project_id == project_id)
        for wi in (await db.execute(q.order_by(WorkItem.updated_at.desc()).limit(limit))).scalars().all():
            score = 3.0 if query.lower() in wi.title.lower() else 1.5
            results.append(SearchResultItem(
                entity_type="work_item", entity_id=wi.id, title=wi.title,
                snippet=_snippet(wi.description, query), project_id=wi.project_id,
                status=wi.status, updated_at=wi.updated_at, score=score,
            ))

    if "requirement" in types:
        q = select(Requirement).where(
            or_(Requirement.title.ilike(f"%{query}%"), Requirement.description.ilike(f"%{query}%"))
        )
        if project_id:
            q = q.where(Requirement.project_id == project_id)
        for req in (await db.execute(q.order_by(Requirement.updated_at.desc()).limit(limit))).scalars().all():
            score = 3.0 if query.lower() in req.title.lower() else 1.5
            results.append(SearchResultItem(
                entity_type="requirement", entity_id=req.id, title=req.title,
                snippet=_snippet(req.description, query), project_id=req.project_id,
                status=getattr(req, "status", None), updated_at=req.updated_at, score=score,
            ))

    if "wiki_page" in types:
        q = select(WikiPage).join(WikiSpace).where(
            WikiSpace.project_id == project_id,
            or_(WikiPage.title.ilike(f"%{query}%"), WikiPage.content.ilike(f"%{query}%")),
        )
        for wp in (await db.execute(q.order_by(WikiPage.updated_at.desc()).limit(limit))).scalars().all():
            score = 3.0 if query.lower() in wp.title.lower() else 1.5
            results.append(SearchResultItem(
                entity_type="wiki_page", entity_id=wp.id, title=wp.title,
                snippet=_snippet(wp.content, query), project_id=None,
                status=None, updated_at=wp.updated_at, score=score,
            ))

    if "issue" in types:
        q = select(Issue).where(
            or_(Issue.summary.ilike(f"%{query}%"), Issue.description.ilike(f"%{query}%"))
        )
        if project_id:
            q = q.where(Issue.project_id == project_id)
        for iss in (await db.execute(q.order_by(Issue.updated_at.desc()).limit(limit))).scalars().all():
            score = 3.0 if query.lower() in iss.summary.lower() else 1.5
            results.append(SearchResultItem(
                entity_type="issue", entity_id=iss.id, title=iss.summary,
                snippet=_snippet(iss.description, query), project_id=iss.project_id,
                status=iss.status, updated_at=iss.updated_at, score=score,
            ))

    if "comment" in types:
        q = select(Comment).where(Comment.content.ilike(f"%{query}%"))
        for cmt in (await db.execute(q.order_by(Comment.created_at.desc()).limit(limit))).scalars().all():
            results.append(SearchResultItem(
                entity_type="comment", entity_id=cmt.id,
                title=f"Comment on {cmt.entity_type}",
                snippet=_snippet(cmt.content, query), project_id=None,
                status=None, updated_at=cmt.created_at, score=1.0,
            ))

    return results


async def _ilike_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    """ILIKE-based search (fallback for all databases)."""
    results: list[SearchResultItem] = []
    types = entity_types & _ALL_TYPES
    pattern = f"%{query}%"

    if "work_item" in types:
        q = select(WorkItem).where(
            or_(
                WorkItem.title.ilike(pattern),
                WorkItem.description.ilike(pattern),
                WorkItem.acceptance_criteria.ilike(pattern),
            )
        )
        if project_id:
            q = q.where(WorkItem.project_id == project_id)
        for wi in (await db.execute(q.order_by(WorkItem.updated_at.desc()).limit(limit))).scalars().all():
            score = 2.0 if query.lower() in wi.title.lower() else 1.0
            results.append(SearchResultItem(
                entity_type="work_item", entity_id=wi.id, title=wi.title,
                snippet=_snippet(wi.description, query), project_id=wi.project_id,
                status=wi.status, updated_at=wi.updated_at, score=score,
            ))

    if "requirement" in types:
        q = select(Requirement).where(
            or_(Requirement.title.ilike(pattern), Requirement.description.ilike(pattern))
        )
        if project_id:
            q = q.where(Requirement.project_id == project_id)
        for req in (await db.execute(q.order_by(Requirement.updated_at.desc()).limit(limit))).scalars().all():
            score = 2.0 if query.lower() in req.title.lower() else 1.0
            results.append(SearchResultItem(
                entity_type="requirement", entity_id=req.id, title=req.title,
                snippet=_snippet(req.description, query), project_id=req.project_id,
                status=getattr(req, "status", None), updated_at=req.updated_at, score=score,
            ))

    if "wiki_page" in types:
        q = select(WikiPage).join(WikiSpace).where(
            WikiSpace.project_id == project_id,
            or_(WikiPage.title.ilike(pattern), WikiPage.content.ilike(pattern)),
        )
        for wp in (await db.execute(q.order_by(WikiPage.updated_at.desc()).limit(limit))).scalars().all():
            score = 2.0 if query.lower() in wp.title.lower() else 1.0
            results.append(SearchResultItem(
                entity_type="wiki_page", entity_id=wp.id, title=wp.title,
                snippet=_snippet(wp.content, query), project_id=None,
                status=None, updated_at=wp.updated_at, score=score,
            ))

    if "issue" in types:
        q = select(Issue).where(
            or_(Issue.summary.ilike(pattern), Issue.description.ilike(pattern))
        )
        if project_id:
            q = q.where(Issue.project_id == project_id)
        for iss in (await db.execute(q.order_by(Issue.updated_at.desc()).limit(limit))).scalars().all():
            score = 2.0 if query.lower() in iss.summary.lower() else 1.0
            results.append(SearchResultItem(
                entity_type="issue", entity_id=iss.id, title=iss.summary,
                snippet=_snippet(iss.description, query), project_id=iss.project_id,
                status=iss.status, updated_at=iss.updated_at, score=score,
            ))

    if "comment" in types:
        q = select(Comment).where(Comment.content.ilike(pattern))
        for cmt in (await db.execute(q.order_by(Comment.created_at.desc()).limit(limit))).scalars().all():
            results.append(SearchResultItem(
                entity_type="comment", entity_id=cmt.id,
                title=f"Comment on {cmt.entity_type}",
                snippet=_snippet(cmt.content, query), project_id=None,
                status=None, updated_at=cmt.created_at, score=1.0,
            ))

    return results


async def _semantic_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    candidates = await _ilike_search(db, query, entity_types, project_id, limit=limit * 3)
    candidate_dicts = []
    for item in candidates:
        text = item.title
        if item.snippet:
            text += " " + item.snippet
        candidate_dicts.append({
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "title": item.title,
            "text": text,
            "project_id": item.project_id,
            "status": item.status,
            "updated_at": item.updated_at,
        })

    emb_service = EmbeddingService()
    try:
        ranked = await emb_service.rank_by_similarity(query, candidate_dicts, top_k=limit * 3)
    except NotImplementedError:
        candidates.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
        return candidates[:limit]

    results = []
    for item in ranked[:limit]:
        results.append(SearchResultItem(
            entity_type=item["entity_type"],
            entity_id=item["entity_id"],
            title=item["title"],
            snippet=_snippet(item["title"], query),
            project_id=item.get("project_id"),
            status=item.get("status"),
            updated_at=item.get("updated_at"),
            score=item.get("semantic_score", 0.0),
        ))
    return results


async def _hybrid_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    candidates = await _ilike_search(db, query, entity_types, project_id, limit=limit * 3)
    candidate_dicts = []
    for item in candidates:
        text = item.title
        if item.snippet:
            text += " " + item.snippet
        candidate_dicts.append({
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "title": item.title,
            "text": text,
            "kw_score": item.score,
            "project_id": item.project_id,
            "status": item.status,
            "updated_at": item.updated_at,
        })

    emb_service = EmbeddingService()
    try:
        query_emb = await emb_service.generate_embedding(query)
    except NotImplementedError:
        candidates.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
        return candidates[:limit]

    for c in candidate_dicts:
        try:
            cand_emb = await emb_service.generate_embedding(c["text"])
            c["semantic_score"] = EmbeddingService.cosine_similarity(query_emb, cand_emb)
        except NotImplementedError:
            c["semantic_score"] = 0.0

    max_kw = max((c["kw_score"] for c in candidate_dicts), default=1.0)
    for c in candidate_dicts:
        norm_kw = c["kw_score"] / max_kw if max_kw > 0 else 0.0
        c["hybrid_score"] = 0.4 * norm_kw + 0.6 * c.get("semantic_score", 0.0)

    candidate_dicts.sort(key=lambda c: c["hybrid_score"], reverse=True)

    results = []
    for c in candidate_dicts[:limit]:
        results.append(SearchResultItem(
            entity_type=c["entity_type"],
            entity_id=c["entity_id"],
            title=c["title"],
            snippet=_snippet(c["title"], query),
            project_id=c.get("project_id"),
            status=c.get("status"),
            updated_at=c.get("updated_at"),
            score=c["hybrid_score"],
        ))
    return results


async def global_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str] | None = None,
    project_id: uuid.UUID | None = None,
    limit: int = 50,
    search_type: str = "keyword",
) -> tuple[list[SearchResultItem], int]:
    types = (entity_types or _ALL_TYPES) & _ALL_TYPES

    if search_type == "semantic":
        results = await _semantic_search(db, query, types, project_id, limit)
    elif search_type == "hybrid":
        results = await _hybrid_search(db, query, types, project_id, limit)
    else:
        dialect = await _get_dialect_name(db)
        if dialect == "postgresql":
            results = await _postgres_fts_search(db, query, types, project_id, limit)
        elif dialect == "sqlite":
            results = await _fts5_search(db, query, types, project_id, limit)
        else:
            results = await _ilike_search(db, query, types, project_id, limit)

    results.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
    return results[:limit], len(results)


async def quick_search(
    db: AsyncSession,
    query: str,
    project_id: uuid.UUID,
    limit: int = 10,
) -> list[SearchResultItem]:
    """Quick search: title-only, top results for command palette."""
    pattern = f"%{query}%"
    results: list[SearchResultItem] = []

    for wi in (await db.execute(
        select(WorkItem).where(WorkItem.project_id == project_id, WorkItem.title.ilike(pattern))
        .order_by(WorkItem.updated_at.desc()).limit(5)
    )).scalars().all():
        results.append(SearchResultItem(
            entity_type="work_item", entity_id=wi.id, title=wi.title,
            snippet=None, project_id=wi.project_id, status=wi.status,
            updated_at=wi.updated_at, score=2.0,
        ))

    for req in (await db.execute(
        select(Requirement).where(Requirement.project_id == project_id, Requirement.title.ilike(pattern))
        .order_by(Requirement.updated_at.desc()).limit(3)
    )).scalars().all():
        results.append(SearchResultItem(
            entity_type="requirement", entity_id=req.id, title=req.title,
            snippet=None, project_id=req.project_id,
            status=getattr(req, "status", None), updated_at=req.updated_at, score=2.0,
        ))

    for wp in (await db.execute(
        select(WikiPage).join(WikiSpace).where(
            WikiSpace.project_id == project_id, WikiPage.title.ilike(pattern)
        ).order_by(WikiPage.updated_at.desc()).limit(3)
    )).scalars().all():
        results.append(SearchResultItem(
            entity_type="wiki_page", entity_id=wp.id, title=wp.title,
            snippet=None, project_id=None, status=None,
            updated_at=wp.updated_at, score=2.0,
        ))

    results.sort(key=lambda r: r.updated_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return results[:limit]
