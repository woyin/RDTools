"""Tests for the embedding cache and ranking helpers."""

from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.search.embedding_service import EmbeddingService


@pytest.fixture(autouse=True)
def _embedding_env(monkeypatch):
    """JR-A03: embeddings require an operator-configured model; tests that
    exercise the happy path set one, and the circuit breaker starts closed."""
    monkeypatch.setattr(get_settings().ai.embedding, "model", "emb-test")
    EmbeddingService.reset_circuit_breaker()
    EmbeddingService._cache.clear()
    yield
    EmbeddingService.reset_circuit_breaker()
    EmbeddingService._cache.clear()


@pytest.fixture(autouse=True)
def _clean_cache():
    EmbeddingService._cache.clear()
    yield
    EmbeddingService._cache.clear()


def _patch_ai_service(monkeypatch, embedding):
    # The service passes model=<ai.embedding.model>; adapt single-arg fakes.
    async def adapted(text, **kwargs):
        return await embedding(text)

    fake_service = SimpleNamespace(provider=SimpleNamespace(embedding=adapted))
    monkeypatch.setattr(
        "app.search.embedding_service.get_ai_service", lambda: fake_service
    )


@pytest.mark.asyncio
async def test_generate_embedding_caches_result(monkeypatch):
    calls = []

    async def fake_embedding(text):
        calls.append(text)
        return [1.0, 0.0]

    _patch_ai_service(monkeypatch, fake_embedding)
    service = EmbeddingService()
    first = await service.generate_embedding("hello")
    second = await service.generate_embedding("hello")
    assert first == second == [1.0, 0.0]
    assert calls == ["hello"]


@pytest.mark.asyncio
async def test_generate_embedding_expires_stale_entry(monkeypatch):
    calls = []

    async def fake_embedding(text):
        calls.append(text)
        return [1.0]

    _patch_ai_service(monkeypatch, fake_embedding)
    service = EmbeddingService()
    await service.generate_embedding("hello")
    ts, emb = EmbeddingService._cache["hello"]
    EmbeddingService._cache["hello"] = (ts - EmbeddingService._CACHE_TTL - 1, emb)
    await service.generate_embedding("hello")
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_set_cached_evicts_oldest_entry(monkeypatch):
    async def fake_embedding(text):
        return [1.0]

    _patch_ai_service(monkeypatch, fake_embedding)
    monkeypatch.setattr(EmbeddingService, "_CACHE_MAX", 1)
    service = EmbeddingService()
    await service.generate_embedding("first")
    await service.generate_embedding("second")
    assert list(EmbeddingService._cache) == ["second"]


def test_cosine_similarity_edge_cases():
    assert EmbeddingService.cosine_similarity([], [1.0]) == 0.0
    assert EmbeddingService.cosine_similarity([0.0], [1.0]) == 0.0
    assert EmbeddingService.cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert EmbeddingService.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)


@pytest.mark.asyncio
async def test_rank_by_similarity_without_embeddings(monkeypatch):
    async def no_embedding(text):
        raise NotImplementedError

    _patch_ai_service(monkeypatch, no_embedding)
    service = EmbeddingService()
    candidates = [{"title": "a", "text": "alpha"}, {"title": "b", "text": "beta"}]
    ranked = await service.rank_by_similarity("q", candidates)
    assert all(c["semantic_score"] == 0.0 for c in ranked)


@pytest.mark.asyncio
async def test_rank_by_similarity_scores_and_sorts(monkeypatch):
    vectors = {
        "query": [1.0, 0.0],
        "close": [0.9, 0.1],
        "far": [0.0, 1.0],
        "broken": None,
    }

    async def fake_embedding(text):
        vector = vectors.get(text)
        if vector is None:
            raise NotImplementedError
        return vector

    _patch_ai_service(monkeypatch, fake_embedding)
    service = EmbeddingService()
    candidates = [
        {"title": "far", "text": "far"},
        {"title": "close", "text": "close"},
        {"title": "", "text": ""},
        {"title": "broken", "text": "broken"},
    ]
    ranked = await service.rank_by_similarity("query", candidates, top_k=3)
    assert len(ranked) == 3
    assert ranked[0]["title"] == "close"
    assert ranked[0]["semantic_score"] > ranked[1]["semantic_score"]
