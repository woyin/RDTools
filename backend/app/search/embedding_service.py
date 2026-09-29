"""Embedding generation for semantic/hybrid search ranking.

JR-A03: embeddings are operator-configured via ``ai.embedding``. With an
empty ``model`` (the default) no embedding network request is ever made and
retrieval falls back to keyword ranking. A configured-but-failing model trips
a process-wide circuit breaker for ``circuit_breaker_minutes`` (default 10):
during the open window no upstream requests are sent and a single warning is
logged per incident.
"""

from __future__ import annotations

import logging
import time

from app.ai.service import get_ai_service
from app.core.config import get_settings

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Thin wrapper over the configured AI provider's embedding API.

    Embeddings are cached in-process for ``_CACHE_TTL`` seconds (bounded by
    ``_CACHE_MAX`` entries) because search re-ranks overlapping candidate sets
    on every query. When embeddings are disabled (no configured model), the
    provider has no embedding support, or the circuit breaker is open the
    calls raise ``NotImplementedError``; callers treat that as "semantic
    score 0" and fall back to keyword ranking.
    """

    _cache: dict[str, tuple[float, list[float]]] = {}
    _CACHE_TTL = 300
    _CACHE_MAX = 500

    # Circuit breaker state (JR-A03). Class-level: services are instantiated
    # per request, the breaker must survive across them.
    _circuit_open_until: float = 0.0

    def __init__(self) -> None:
        self._service = get_ai_service()

    @classmethod
    def reset_circuit_breaker(cls) -> None:
        """Test helper: close the breaker and clear the one-shot warning."""
        cls._circuit_open_until = 0.0

    @classmethod
    def circuit_is_open(cls) -> bool:
        return time.time() < cls._circuit_open_until

    def _ensure_usable(self) -> str:
        """Return the configured embedding model or raise NotImplementedError.

        Raises when embeddings are disabled, unconfigured, or the circuit
        breaker is open — always without touching the network.
        """
        cfg = get_settings().ai.embedding
        if not cfg.enabled or not cfg.model.strip() or self.circuit_is_open():
            raise NotImplementedError
        return cfg.model.strip()

    @classmethod
    def _trip_circuit(cls) -> None:
        cfg = get_settings().ai.embedding
        cls._circuit_open_until = time.time() + cfg.circuit_breaker_minutes * 60
        logger.warning(
            "Embedding 调用失败，熔断 %s 分钟内不再请求上游（ai.embedding.model=%s）",
            cfg.circuit_breaker_minutes,
            cfg.model,
        )

    def _get_cached(self, text: str) -> list[float] | None:
        now = time.time()
        if text in self._cache:
            ts, emb = self._cache[text]
            if now - ts < self._CACHE_TTL:
                return emb
            del self._cache[text]
        return None

    def _set_cached(self, text: str, embedding: list[float]) -> None:
        if len(self._cache) >= self._CACHE_MAX:
            oldest = min(self._cache.keys(), key=lambda k: self._cache[k][0])
            del self._cache[oldest]
        self._cache[text] = (time.time(), embedding)

    async def generate_embedding(self, text: str) -> list[float]:
        model = self._ensure_usable()
        cached = self._get_cached(text)
        if cached is not None:
            return cached
        try:
            emb = await self._service.provider.embedding(text, model=model)
        except NotImplementedError:
            raise
        except Exception:
            # One upstream failure opens the breaker: the remaining window
            # serves keyword-only results without any network requests.
            self._trip_circuit()
            raise NotImplementedError
        self._set_cached(text, emb)
        return emb

    @staticmethod
    def cosine_similarity(a: list[float], b: list[float]) -> float:
        if not a or not b:
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(y * y for y in b) ** 0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)

    async def _score_candidate(self, candidate: dict, query_emb: list[float], query_norm: float) -> None:
        """Compute and store the semantic score for one candidate."""
        text = candidate.get("text") or candidate.get("title", "")
        if not text:
            candidate["semantic_score"] = 0.0
            return
        try:
            cand_emb = await self.generate_embedding(text)
            dot = sum(x * y for x, y in zip(query_emb, cand_emb))
            cand_norm = sum(y * y for y in cand_emb) ** 0.5
            candidate["semantic_score"] = (
                dot / (query_norm * cand_norm)
                if query_norm and cand_norm else 0.0
            )
        except NotImplementedError:
            candidate["semantic_score"] = 0.0

    async def rank_by_similarity(
        self, query: str, candidates: list[dict], top_k: int = 20
    ) -> list[dict]:
        try:
            query_emb = await self.generate_embedding(query)
        except NotImplementedError:
            for c in candidates:
                c["semantic_score"] = 0.0
            return candidates

        # Precompute the query norm once; it is reused for every candidate.
        query_norm = sum(x * x for x in query_emb) ** 0.5
        for c in candidates:
            await self._score_candidate(c, query_emb, query_norm)

        candidates.sort(key=lambda x: x["semantic_score"], reverse=True)
        return candidates[:top_k]
