"""Lightweight in-memory TTL cache for metrics (Phase 4 performance).

In production this should be backed by Redis. For now uses a simple
dict-based cache with TTL expiry to avoid re-computing expensive metrics
on every request.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")

# Module-level cache store: key -> (timestamp, value)
_CACHE: dict[str, tuple[float, Any]] = {}


class MetricsCache:
    """TTL-based cache for metric computations."""

    def __init__(self, ttl_seconds: int = 300):
        """Default TTL: 5 minutes."""
        self.ttl = ttl_seconds

    async def get_or_compute(
        self,
        key: str,
        compute_fn: Callable[..., Awaitable[T]],
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Return cached value if fresh, otherwise compute and cache."""
        now = time.time()
        cached = _CACHE.get(key)
        if cached and (now - cached[0]) < self.ttl:
            return cached[1]  # type: ignore[return-value]

        result = await compute_fn(*args, **kwargs)
        _CACHE[key] = (now, result)
        return result

    @staticmethod
    def invalidate(pattern: str = "") -> int:
        """Invalidate cache entries matching a prefix pattern."""
        if not pattern:
            count = len(_CACHE)
            _CACHE.clear()
            return count
        keys_to_remove = [k for k in _CACHE if k.startswith(pattern)]
        for k in keys_to_remove:
            del _CACHE[k]
        return len(keys_to_remove)
