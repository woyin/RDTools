"""Service-level tests for cross-entity search backends."""

import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.core.config import get_settings
from app.models.comment import Comment
from app.models.project import Project
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem
from app.search.embedding_service import EmbeddingService
from app.search.service import (
    _get_dialect_name,
    _ilike_search,
    _postgres_fts_search,
    _snippet,
    global_search,
    quick_search,
)

KEYWORD = "zebra"


@pytest_asyncio.fixture
async def seeded_project(db_session, seed_user, seed_project):
    work_item = WorkItem(
        title=f"{KEYWORD} work item",
        description="found in body",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
    )
    db_session.add(work_item)
    # JR-M08: requirements are requirement-kind work items.
    db_session.add(
        WorkItem(
            title=f"{KEYWORD} requirement",
            description="requirement body",
            project_id=seed_project.id,
            reporter_id=seed_user.id,
            requirement_kind="functional",
        )
    )
    db_session.add(
        # JR-M06: the pre-merge Issue fixture — defects are bug-type work items.
        WorkItem(
            project_id=seed_project.id,
            type="bug",
            title=f"{KEYWORD} issue",
            description="issue body",
            status="needs_triage",
            reporter_id=seed_user.id,
        )
    )
    space = WikiSpace(project_id=seed_project.id, name="space")
    db_session.add(space)
    await db_session.flush()
    db_session.add(
        WikiPage(
            space_id=space.id,
            title=f"{KEYWORD} page",
            content="wiki body",
            author_id=seed_user.id,
        )
    )
    db_session.add(
        Comment(
            entity_type="work_item",
            entity_id=work_item.id,
            author_id=seed_user.id,
            content=f"a {KEYWORD} comment",
        )
    )
    await db_session.flush()
    return seed_project


# ---------------------------------------------------------------------------
# _snippet
# ---------------------------------------------------------------------------

def test_snippet_none_text():
    assert _snippet(None, KEYWORD) is None


def test_snippet_no_match_truncates():
    long_text = "x" * 250
    snippet = _snippet(long_text, KEYWORD)
    assert snippet == "x" * 200 + "..."


def test_snippet_no_match_short_text():
    assert _snippet("short text", KEYWORD) == "short text"


def test_snippet_match_with_surrounding_context():
    text = "a" * 100 + f" {KEYWORD} " + "b" * 200
    snippet = _snippet(text, KEYWORD)
    assert snippet.startswith("...")
    assert KEYWORD in snippet
    assert snippet.endswith("...")


# ---------------------------------------------------------------------------
# dialect detection
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_dialect_fallback_without_bind():
    assert await _get_dialect_name(SimpleNamespace(bind=None)) == "sqlite"


@pytest.mark.asyncio
async def test_dialect_sqlite_session(db_session):
    assert await _get_dialect_name(db_session) == "sqlite"


# ---------------------------------------------------------------------------
# backend coverage
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ilike_search_all_entity_types(db_session, seeded_project):
    results = await _ilike_search(
        db_session, KEYWORD,
        {"work_item", "requirement", "wiki_page", "issue", "comment"},
        seeded_project.id, 50,
    )
    types = {item.entity_type for item in results}
    # "issue" is still an accepted search type but maps onto bug-type work
    # items, so results carry entity_type="work_item" (JR-M06).
    assert types == {"work_item", "requirement", "wiki_page", "comment"}


@pytest.mark.asyncio
async def test_postgres_fts_search_all_entity_types(db_session, seeded_project):
    results = await _postgres_fts_search(
        db_session, KEYWORD,
        {"work_item", "requirement", "wiki_page", "issue", "comment"},
        seeded_project.id, 50,
    )
    types = {item.entity_type for item in results}
    assert types == {"work_item", "requirement", "wiki_page", "comment"}
    title_hit = next(r for r in results if r.entity_type == "work_item")
    assert title_hit.score == 3.0


@pytest.mark.asyncio
async def test_postgres_fts_short_query_falls_back_to_ilike(db_session, seeded_project):
    results = await _postgres_fts_search(
        db_session, "z", {"work_item"}, seeded_project.id, 50
    )
    assert any(item.entity_type == "work_item" for item in results)


@pytest.mark.asyncio
async def test_postgres_fts_empty_words(db_session, seeded_project):
    results = await _postgres_fts_search(
        db_session, "   ", {"work_item"}, seeded_project.id, 50
    )
    assert results == []


# ---------------------------------------------------------------------------
# global_search dispatch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_global_search_keyword_sqlite(db_session, seeded_project):
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id
    )
    assert total >= 5
    assert results[0].score >= results[-1].score


@pytest.mark.asyncio
async def test_global_search_comments_are_limited_to_the_requested_project(
    db_session, seed_user, seed_project,
):
    other_project = Project(
        name="Other project",
        key=f"O{uuid.uuid4().hex[:8].upper()}",
        owner_id=seed_user.id,
    )
    db_session.add(other_project)
    allowed_item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="Allowed item",
    )
    hidden_item = WorkItem(
        project_id=other_project.id,
        reporter_id=seed_user.id,
        title="Other project's item",
    )
    db_session.add_all([allowed_item, hidden_item])
    await db_session.flush()
    allowed_comment = Comment(
        entity_type="work_item",
        entity_id=allowed_item.id,
        author_id=seed_user.id,
        content="shared retrieval phrase",
    )
    hidden_comment = Comment(
        entity_type="work_item",
        entity_id=hidden_item.id,
        author_id=seed_user.id,
        content="shared retrieval phrase",
    )
    allowed_project_comment = Comment(
        entity_type="project",
        entity_id=seed_project.id,
        author_id=seed_user.id,
        content="shared retrieval phrase",
    )
    db_session.add_all([allowed_comment, allowed_project_comment, hidden_comment])
    await db_session.flush()

    results, total, _mode = await global_search(
        db_session,
        "shared retrieval phrase",
        entity_types={"comment"},
        project_id=seed_project.id,
    )

    assert total == 2
    assert {result.entity_id for result in results} == {
        allowed_comment.id,
        allowed_project_comment.id,
    }
    assert all(result.project_id == seed_project.id for result in results)


@pytest.mark.asyncio
async def test_search_result_pins_the_current_work_item_revision(
    db_session, seed_user, seed_project,
):
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        title="versioned retrieval target",
        description="current source text",
        revision=4,
    )
    db_session.add(item)
    await db_session.flush()

    first, _, _mode = await global_search(
        db_session,
        "versioned retrieval target",
        entity_types={"work_item"},
        project_id=seed_project.id,
    )

    assert first[0].source_version == "revision:4"

    item.revision = 5
    item.description = "updated source text"
    await db_session.flush()
    second, _, _mode2 = await global_search(
        db_session,
        "versioned retrieval target",
        entity_types={"work_item"},
        project_id=seed_project.id,
    )

    assert second[0].source_version == "revision:5"


@pytest.mark.asyncio
async def test_global_search_dispatches_postgres_backend(
    db_session, seeded_project, monkeypatch
):
    async def pg_dialect(_db):
        return "postgresql"

    monkeypatch.setattr("app.search.service._get_dialect_name", pg_dialect)
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_unknown_dialect_uses_ilike(
    db_session, seeded_project, monkeypatch
):
    async def other_dialect(_db):
        return "mysql"

    monkeypatch.setattr("app.search.service._get_dialect_name", other_dialect)
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_semantic_without_embeddings(
    db_session, seeded_project, monkeypatch
):
    async def zero_rank(self, query, candidates, top_k=20):
        for c in candidates:
            c["semantic_score"] = 0.0
        return candidates[:top_k]

    monkeypatch.setattr(
        "app.search.embedding_service.EmbeddingService.rank_by_similarity", zero_rank
    )
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="semantic"
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_semantic_fallback_on_not_implemented(
    db_session, seeded_project, monkeypatch
):
    async def boom(self, query, candidates, top_k=20):
        raise NotImplementedError

    monkeypatch.setattr(
        "app.search.embedding_service.EmbeddingService.rank_by_similarity", boom
    )
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="semantic"
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_hybrid_without_embeddings(
    db_session, seeded_project, monkeypatch
):
    async def no_embedding(self, text):
        raise NotImplementedError

    monkeypatch.setattr(
        "app.search.embedding_service.EmbeddingService.generate_embedding",
        no_embedding,
    )
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="hybrid"
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_hybrid_with_embeddings(
    db_session, seeded_project, monkeypatch
):
    async def fake_embedding(self, text):
        return [1.0, 0.0]

    monkeypatch.setattr(
        "app.search.embedding_service.EmbeddingService.generate_embedding",
        fake_embedding,
    )
    results, total, mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="hybrid"
    )
    assert total >= 5
    assert all(item.score >= 0 for item in results)
    assert mode == "hybrid"


@pytest.mark.asyncio
async def test_global_search_hybrid_partial_embedding_failure(
    db_session, seeded_project, monkeypatch
):
    async def partial_embedding(self, text):
        if text == KEYWORD:
            return [1.0, 0.0]
        raise NotImplementedError

    monkeypatch.setattr(
        "app.search.embedding_service.EmbeddingService.generate_embedding",
        partial_embedding,
    )
    results, total, _mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="hybrid"
    )
    assert total >= 5


@pytest.mark.asyncio
async def test_global_search_keyword_mode_reports_keyword(
    db_session, seeded_project
):
    results, total, mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="keyword"
    )
    assert total >= 5
    assert mode == "keyword"


@pytest.mark.asyncio
async def test_unconfigured_embedding_never_sends_a_request_and_reports_keyword(
    db_session, seeded_project, monkeypatch
):
    """JR-A03 acceptance 1: default config (no embedding model) → keyword
    retrieval_mode and zero embedding network requests."""
    settings = get_settings()
    monkeypatch.setattr(settings.ai.embedding, "model", "")

    class ForbiddenProvider:
        calls = 0

        async def embedding(self, text, **kwargs):
            ForbiddenProvider.calls += 1
            raise AssertionError("embedding request must not be sent")

    class ForbiddenService:
        provider = ForbiddenProvider()

    monkeypatch.setattr(
        "app.search.embedding_service.get_ai_service", lambda: ForbiddenService()
    )

    results, total, mode = await global_search(
        db_session, KEYWORD, project_id=seeded_project.id, search_type="hybrid"
    )
    assert total >= 5
    assert mode == "keyword"
    assert ForbiddenProvider.calls == 0


@pytest.mark.asyncio
async def test_failing_embedding_model_trips_circuit_breaker_after_one_request(
    db_session, seeded_project, monkeypatch
):
    """JR-A03 acceptance 2: a 404-ing embedding model configured → 20
    consecutive searches trigger at most 1 upstream request."""
    settings = get_settings()
    monkeypatch.setattr(settings.ai.embedding, "model", "emb-404")
    monkeypatch.setattr(settings.ai.embedding, "circuit_breaker_minutes", 10)

    class FailingProvider:
        calls = 0

        async def embedding(self, text, **kwargs):
            FailingProvider.calls += 1
            raise RuntimeError("404 model not found")

    class FailingService:
        provider = FailingProvider()

    monkeypatch.setattr(
        "app.search.embedding_service.get_ai_service", lambda: FailingService()
    )

    EmbeddingService.reset_circuit_breaker()
    EmbeddingService._cache.clear()
    try:
        modes = []
        for _ in range(20):
            _, _, mode = await global_search(
                db_session, KEYWORD, project_id=seeded_project.id, search_type="hybrid"
            )
            modes.append(mode)
        assert FailingProvider.calls <= 1
        assert all(m == "keyword" for m in modes)
    finally:
        EmbeddingService.reset_circuit_breaker()
        EmbeddingService._cache.clear()


# ---------------------------------------------------------------------------
# quick_search
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_quick_search_includes_requirements_and_wiki(db_session, seeded_project):
    results = await quick_search(db_session, KEYWORD, seeded_project.id)
    types = {item.entity_type for item in results}
    assert {"work_item", "requirement", "wiki_page"} <= types
