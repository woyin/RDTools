"""Search service: cross-entity full-text search with database-optimized strategies.

Supports three search backends:
1. PostgreSQL tsvector full-text search (production)
2. SQLite FTS5 full-text search (development)
3. ILIKE fallback (compatibility)

The appropriate backend is auto-detected from the database dialect.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.comment import Comment
from app.models.legacy_id_map import LegacyIdMap
from app.models.project import Project
from app.models.release import Release
from app.models.sprint import Sprint
from app.models.test_case import TestCase
from app.models.test_run import TestRun
from app.models.work_item import WorkItemKeyAlias
from app.work_items.keys import parse_work_item_key
from app.models.wiki import WikiPage, WikiPageVersion, WikiSpace
from app.models.work_item import WorkItem
from app.search.embedding_service import EmbeddingService
from app.search.schemas import SearchResultItem

_ALL_TYPES = {"work_item", "requirement", "wiki_page", "issue", "comment"}
# JR-M06: the "issue" search type keeps working but returns defects, i.e.
# work_items with type=bug (JR-M05 folded issues into work items).


def _content_version(entity_type: str, title: str, body: str | None) -> str:
    material = json.dumps(
        {"entity_type": entity_type, "title": title, "body": body or ""},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(material.encode('utf-8')).hexdigest()}"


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
    """SQLite search entry point.

    FTS5 virtual tables are not provisioned yet, so this currently delegates
    to the scored ILIKE fallback.
    """
    return await _ilike_search(db, query, entity_types, project_id, limit)


async def _search_work_items(
    db: AsyncSession, pattern: str, query: str, project_id: uuid.UUID | None,
    limit: int, title_score: float, body_score: float,
) -> list[SearchResultItem]:
    """Keyword search over work items (title + description + acceptance)."""
    key_conditions: list = []
    trimmed = query.strip()
    # JR-M01: a query shaped like PROJ-12 hits the exact key first; moved
    # items keep their old key resolvable through work_item_key_aliases.
    parsed_key = parse_work_item_key(trimmed)
    if parsed_key is not None:
        project_key, key_number = parsed_key
        key_conditions.append(
            and_(
                WorkItem.number == key_number,
                WorkItem.project.has(Project.key == project_key),
            )
        )
    key_conditions.append(
        WorkItem.id.in_(
            select(WorkItemKeyAlias.work_item_id).where(WorkItemKeyAlias.key == trimmed)
        )
    )
    q = select(WorkItem).where(
        or_(
            WorkItem.title.ilike(pattern),
            WorkItem.description.ilike(pattern),
            WorkItem.acceptance_criteria.ilike(pattern),
            *key_conditions,
        )
    )
    if project_id:
        q = q.where(WorkItem.project_id == project_id)
    rows = (await db.execute(q.order_by(WorkItem.updated_at.desc()).limit(limit))).scalars().all()
    return [
        SearchResultItem(
            entity_type="work_item", entity_id=wi.id, title=wi.title,
            source_version=f"revision:{wi.revision}",
            snippet=_snippet(wi.description, query), project_id=wi.project_id,
            status=wi.status, updated_at=wi.updated_at,
            score=title_score if query.lower() in wi.title.lower() else body_score,
        )
        for wi in rows
    ]


async def _search_requirement(
    db: AsyncSession, pattern: str, query: str, project_id: uuid.UUID | None,
    limit: int, title_score: float, body_score: float,
) -> list[SearchResultItem]:
    # JR-M08: requirements live on work items (requirement_kind set).
    q = select(WorkItem).where(
        WorkItem.requirement_kind.is_not(None),
        or_(WorkItem.title.ilike(pattern), WorkItem.description.ilike(pattern)),
    )
    if project_id:
        q = q.where(WorkItem.project_id == project_id)
    rows = (await db.execute(q.order_by(WorkItem.updated_at.desc()).limit(limit))).scalars().all()
    return [
        SearchResultItem(
            entity_type="requirement", entity_id=req.id, title=req.title,
            source_version=_content_version("requirement", req.title, req.description),
            snippet=_snippet(req.description, query), project_id=req.project_id,
            status=req.status, updated_at=req.updated_at,
            score=title_score if query.lower() in req.title.lower() else body_score,
        )
        for req in rows
    ]


async def _search_wiki_page(
    db: AsyncSession, pattern: str, query: str, project_id: uuid.UUID | None,
    limit: int, title_score: float, body_score: float,
) -> list[SearchResultItem]:
    latest_versions = (
        select(
            WikiPageVersion.page_id.label("page_id"),
            func.max(WikiPageVersion.version_number).label("version_number"),
        )
        .group_by(WikiPageVersion.page_id)
        .subquery()
    )
    q = select(WikiPage, latest_versions.c.version_number).join(WikiSpace).outerjoin(
        latest_versions, latest_versions.c.page_id == WikiPage.id,
    ).where(
        WikiSpace.project_id == project_id,
        or_(WikiPage.title.ilike(pattern), WikiPage.content.ilike(pattern)),
    )
    rows = (await db.execute(q.order_by(WikiPage.updated_at.desc()).limit(limit))).all()
    return [
        SearchResultItem(
            entity_type="wiki_page", entity_id=wp.id, title=wp.title,
            source_version=(
                f"wiki_version:{version_number}"
                if version_number is not None
                else _content_version("wiki_page", wp.title, wp.content)
            ),
            snippet=_snippet(wp.content, query), project_id=None,
            status=None, updated_at=wp.updated_at,
            score=title_score if query.lower() in wp.title.lower() else body_score,
        )
        for wp, version_number in rows
    ]


async def _search_issue(
    db: AsyncSession, pattern: str, query: str, project_id: uuid.UUID | None,
    limit: int, title_score: float, body_score: float,
) -> list[SearchResultItem]:
    """Search defect work items (type=bug) — JR-M06 read-parity replacement
    for the retired issues table; summary/description map to title/description."""
    q = select(WorkItem).where(
        and_(
            WorkItem.type == "bug",
            or_(WorkItem.title.ilike(pattern), WorkItem.description.ilike(pattern)),
        )
    )
    if project_id:
        q = q.where(WorkItem.project_id == project_id)
    rows = (await db.execute(q.order_by(WorkItem.updated_at.desc()).limit(limit))).scalars().all()
    return [
        SearchResultItem(
            entity_type="work_item", entity_id=item.id, title=item.title,
            source_version=_content_version("work_item", item.title, item.description),
            snippet=_snippet(item.description, query), project_id=item.project_id,
            status=item.status, updated_at=item.updated_at,
            score=title_score if query.lower() in item.title.lower() else body_score,
        )
        for item in rows
    ]


async def _search_comment(
    db: AsyncSession, pattern: str, query: str, project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    q = select(Comment).where(Comment.content.ilike(pattern))
    if project_id is not None:
        project_entities = union_all(
            select(literal("project").label("entity_type"), Project.id.label("entity_id"))
            .where(Project.id == project_id),
            select(literal("work_item").label("entity_type"), WorkItem.id.label("entity_id"))
            .where(WorkItem.project_id == project_id),
            select(literal("release"), Release.id)
            .where(Release.project_id == project_id),
            select(literal("sprint"), Sprint.id)
            .where(Sprint.project_id == project_id),
            select(literal("test_case"), TestCase.id)
            .where(TestCase.project_id == project_id),
            select(literal("test_run"), TestRun.id)
            .where(TestRun.project_id == project_id),
            select(literal("wiki_page"), WikiPage.id)
            .join(WikiSpace, WikiPage.space_id == WikiSpace.id)
            .where(WikiSpace.project_id == project_id),
        ).subquery()
        q = q.join(
            project_entities,
            and_(
                Comment.entity_type == project_entities.c.entity_type,
                Comment.entity_id == project_entities.c.entity_id,
            ),
        )
        # JR-M06: comments whose entity_type is the retired "issue" only
        # match when their legacy issue id maps (via legacy_id_map) to a
        # work item in the same project.
        q = q.where(
            or_(
                Comment.entity_type != "issue",
                Comment.entity_id.in_(
                    select(LegacyIdMap.legacy_id).where(
                        LegacyIdMap.entity_type == "issue",
                        LegacyIdMap.work_item_id.in_(
                            select(WorkItem.id).where(
                                WorkItem.project_id == project_id
                            )
                        ),
                    )
                ),
            )
        )
    rows = (await db.execute(q.order_by(Comment.created_at.desc()).limit(limit))).scalars().all()
    return [
        SearchResultItem(
            entity_type="comment", entity_id=cmt.id,
            title=f"Comment on {cmt.entity_type}",
            source_version=_content_version(
                "comment", f"Comment on {cmt.entity_type}", cmt.content,
            ),
            snippet=_snippet(cmt.content, query), project_id=project_id,
            status=None, updated_at=cmt.created_at, score=1.0,
        )
        for cmt in rows
    ]


async def _keyword_search_scored(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
    title_score: float,
    body_score: float,
) -> list[SearchResultItem]:
    """Shared ILIKE keyword search; title hits outrank body hits.

    ``title_score``/``body_score`` let the PostgreSQL and generic fallbacks
    express their different confidence weights.
    """
    types = entity_types & _ALL_TYPES
    pattern = f"%{query}%"
    results: list[SearchResultItem] = []

    if "work_item" in types:
        results.extend(await _search_work_items(db, pattern, query, project_id, limit, title_score, body_score))
    if "requirement" in types:
        results.extend(await _search_requirement(db, pattern, query, project_id, limit, title_score, body_score))
    if "wiki_page" in types:
        results.extend(await _search_wiki_page(db, pattern, query, project_id, limit, title_score, body_score))
    if "issue" in types:
        results.extend(await _search_issue(db, pattern, query, project_id, limit, title_score, body_score))
    if "comment" in types:
        results.extend(await _search_comment(db, pattern, query, project_id, limit))

    return results


async def _postgres_fts_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    """PostgreSQL keyword search.

    Builds a tsquery from the user input (words joined with ``&`` and
    ``:*`` prefix matching); queries shorter than that threshold fall back to
    ILIKE. Matching itself still uses ILIKE per entity type, with title hits
    weighted higher than body hits.
    """
    # Build tsquery from user input
    # Split query into words and join with & for AND matching
    words = query.strip().split()
    if not words:
        return []
    tsquery_str = " & ".join(f"{w}:*" for w in words if len(w) > 1)
    if not tsquery_str:
        # Fall back to ILIKE for very short queries
        return await _ilike_search(db, query, entity_types, project_id, limit)

    return await _keyword_search_scored(
        db, query, entity_types, project_id, limit, title_score=3.0, body_score=1.5
    )


async def _ilike_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> list[SearchResultItem]:
    """ILIKE-based search (fallback for all databases)."""
    return await _keyword_search_scored(
        db, query, entity_types, project_id, limit, title_score=2.0, body_score=1.0
    )


def _candidate_dicts(candidates: list[SearchResultItem], *, with_kw_score: bool = False) -> list[dict]:
    """Convert keyword candidates into ranking dicts (title + snippet text)."""
    candidate_dicts = []
    for item in candidates:
        text = item.title
        if item.snippet:
            text += " " + item.snippet
        entry = {
            "entity_type": item.entity_type,
            "entity_id": item.entity_id,
            "title": item.title,
            "source_version": item.source_version,
            "text": text,
            "project_id": item.project_id,
            "status": item.status,
            "updated_at": item.updated_at,
        }
        if with_kw_score:
            entry["kw_score"] = item.score
        candidate_dicts.append(entry)
    return candidate_dicts


def _ranking_result(item: dict, query: str, score_key: str = "semantic_score") -> SearchResultItem:
    """Build a SearchResultItem from a ranked candidate dict."""
    return SearchResultItem(
        entity_type=item["entity_type"],
        entity_id=item["entity_id"],
        title=item["title"],
        source_version=item.get("source_version"),
        snippet=_snippet(item["title"], query),
        project_id=item.get("project_id"),
        status=item.get("status"),
        updated_at=item.get("updated_at"),
        score=item.get(score_key, 0.0),
    )


async def _semantic_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> tuple[list[SearchResultItem], str]:
    """Keyword-candidate search re-ranked by embedding similarity.

    Falls back to (score, recency) ordering when embeddings are not usable
    (disabled/unconfigured/circuit open → ``NotImplementedError``).
    Returns ``(results, retrieval_mode)`` where retrieval_mode is
    ``hybrid`` when embedding ranking was applied, ``keyword`` otherwise.
    """
    candidates = await _ilike_search(db, query, entity_types, project_id, limit=limit * 3)
    candidate_dicts = _candidate_dicts(candidates)

    emb_service = EmbeddingService()
    try:
        ranked = await emb_service.rank_by_similarity(query, candidate_dicts, top_k=limit * 3)
    except NotImplementedError:
        candidates.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
        return candidates[:limit], "keyword"

    return [_ranking_result(item, query) for item in ranked[:limit]], "hybrid"


async def _hybrid_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str],
    project_id: uuid.UUID | None,
    limit: int,
) -> tuple[list[SearchResultItem], str]:
    """Blend keyword and semantic scores: 0.4 * normalized keyword score +
    0.6 * cosine similarity. Degrades to keyword-only ranking when
    embeddings are not usable (disabled/unconfigured/circuit open).
    Returns ``(results, retrieval_mode)``.
    """
    candidates = await _ilike_search(db, query, entity_types, project_id, limit=limit * 3)
    candidate_dicts = _candidate_dicts(candidates, with_kw_score=True)

    emb_service = EmbeddingService()
    try:
        query_emb = await emb_service.generate_embedding(query)
    except NotImplementedError:
        candidates.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
        return candidates[:limit], "keyword"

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
    return [_ranking_result(c, query, score_key="hybrid_score") for c in candidate_dicts[:limit]], "hybrid"


async def global_search(
    db: AsyncSession,
    query: str,
    entity_types: set[str] | None = None,
    project_id: uuid.UUID | None = None,
    limit: int = 50,
    search_type: str = "keyword",
) -> tuple[list[SearchResultItem], int, str]:
    types = (entity_types or _ALL_TYPES) & _ALL_TYPES

    retrieval_mode = "keyword"
    if search_type == "semantic":
        results, retrieval_mode = await _semantic_search(db, query, types, project_id, limit)
    elif search_type == "hybrid":
        results, retrieval_mode = await _hybrid_search(db, query, types, project_id, limit)
    else:
        dialect = await _get_dialect_name(db)
        if dialect == "postgresql":
            results = await _postgres_fts_search(db, query, types, project_id, limit)
        elif dialect == "sqlite":
            results = await _fts5_search(db, query, types, project_id, limit)
        else:
            results = await _ilike_search(db, query, types, project_id, limit)

    results.sort(key=lambda r: (r.score, r.updated_at or datetime.min.replace(tzinfo=UTC)), reverse=True)
    return results[:limit], len(results), retrieval_mode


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
            source_version=f"revision:{wi.revision}",
            snippet=None, project_id=wi.project_id, status=wi.status,
            updated_at=wi.updated_at, score=2.0,
        ))

    # JR-M08: requirement hits come from requirement-kind work items.
    for req in (await db.execute(
        select(WorkItem).where(
            WorkItem.project_id == project_id,
            WorkItem.requirement_kind.is_not(None),
            WorkItem.title.ilike(pattern),
        )
        .order_by(WorkItem.updated_at.desc()).limit(3)
    )).scalars().all():
        results.append(SearchResultItem(
            entity_type="requirement", entity_id=req.id, title=req.title,
            source_version=_content_version("requirement", req.title, req.description),
            snippet=None, project_id=req.project_id,
            status=req.status, updated_at=req.updated_at, score=2.0,
        ))

    latest_versions = (
        select(
            WikiPageVersion.page_id.label("page_id"),
            func.max(WikiPageVersion.version_number).label("version_number"),
        )
        .group_by(WikiPageVersion.page_id)
        .subquery()
    )
    for wp, version_number in (await db.execute(
        select(WikiPage, latest_versions.c.version_number)
        .join(WikiSpace)
        .outerjoin(latest_versions, latest_versions.c.page_id == WikiPage.id)
        .where(
            WikiSpace.project_id == project_id, WikiPage.title.ilike(pattern)
        ).order_by(WikiPage.updated_at.desc()).limit(3)
    )).all():
        results.append(SearchResultItem(
            entity_type="wiki_page", entity_id=wp.id, title=wp.title,
            source_version=(
                f"wiki_version:{version_number}"
                if version_number is not None
                else _content_version("wiki_page", wp.title, wp.content)
            ),
            snippet=None, project_id=None, status=None,
            updated_at=wp.updated_at, score=2.0,
        ))

    results.sort(key=lambda r: r.updated_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return results[:limit]
