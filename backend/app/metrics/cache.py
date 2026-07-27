"""Lightweight in-memory TTL cache for metrics (Phase 4 performance).

In production this should be backed by Redis. For now uses a simple
dict-based cache with TTL expiry to avoid re-computing expensive metrics
on every request.

The store is bounded: reads opportunistically evict expired entries, and a
hard size cap (``MAX_ENTRIES``) guards against unbounded growth by evicting
the oldest entries first.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

T = TypeVar("T")

# Maximum number of cached entries before oldest are evicted. Picked generously
# to cover per-project metric keys while keeping memory predictable.
MAX_ENTRIES = 1024

# Upper bound on the TTL we track for eviction. Individual MetricsCache
# instances may use shorter TTLs; this is the worst-case used to decide
# whether an entry can possibly still be fresh.
_MAX_TTL = 3600

# Module-level cache store: key -> (timestamp, value). Ordered by insertion so
# the oldest entries can be evicted in FIFO order when the cap is reached.
_CACHE: OrderedDict[str, tuple[float, Any]] = OrderedDict()


def _evict_expired(now: float) -> None:
    """Drop expired entries to reclaim memory on read/write paths."""
    # Iterate over a snapshot so we can mutate during iteration.
    for key, (ts, _value) in list(_CACHE.items()):
        if (now - ts) >= _MAX_TTL:
            del _CACHE[key]


class MetricsCache:
    """TTL-based cache for metric computations."""

    def __init__(self, ttl_seconds: int = 300):
        """Create a cache view with the given TTL (default: 5 minutes)."""
        self.ttl = ttl_seconds

    async def get_or_compute(
        self,
        key: str,
        compute_fn: Callable[..., Awaitable[T]],
        *args: Any,
        **kwargs: Any,
    ) -> T:
        """Return the cached value if fresh, otherwise compute and cache it.

        Opportunistically evicts expired entries and enforces ``MAX_ENTRIES``
        so the process-wide store cannot grow without bound.
        """
        now = time.time()
        # Cheap periodic cleanup: only run the sweep on a fraction of calls to
        # avoid adding overhead on the hot path.
        if len(_CACHE) > 0 and int(now) % 64 == 0:
            _evict_expired(now)

        cached = _CACHE.get(key)
        if cached and (now - cached[0]) < self.ttl:
            # Mark as recently accessed without extending its TTL.
            _CACHE.move_to_end(key)
            return cached[1]  # type: ignore[return-value]

        result = await compute_fn(*args, **kwargs)
        # Enforce the size cap by evicting the oldest entries before inserting.
        while len(_CACHE) >= MAX_ENTRIES:
            _CACHE.popitem(last=False)
        _CACHE[key] = (now, result)
        return result

    @staticmethod
    def invalidate(pattern: str = "") -> int:
        """Invalidate cache entries whose key starts with ``pattern``.

        An empty pattern clears the entire cache. Returns the number of
        entries removed.
        """
        if not pattern:
            count = len(_CACHE)
            _CACHE.clear()
            return count
        keys_to_remove = [k for k in _CACHE if k.startswith(pattern)]
        for k in keys_to_remove:
            del _CACHE[k]
        return len(keys_to_remove)

    @staticmethod
    def stats() -> dict[str, int]:
        """Return a snapshot of the cache size for observability/debugging."""
        return {"entries": len(_CACHE), "max_entries": MAX_ENTRIES}
