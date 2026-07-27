"""Statistical helpers for metric aggregation."""

from __future__ import annotations

import statistics
from collections.abc import Sequence


def percentile(data: Sequence[float], pct: float) -> float | None:
    """Return the ``pct`` percentile (0-100) of ``data``, or ``None`` if empty.

    Uses linear interpolation between closest ranks (same as NumPy's default).
    """
    return _percentile_sorted(sorted(data), pct)


def _percentile_sorted(s: list[float], pct: float) -> float | None:
    """Percentile of an already-sorted sequence (no defensive re-sort)."""
    if not s:
        return None
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    if f == c:
        return s[f]
    return s[f] + (s[c] - s[f]) * (k - f)


def stats_summary(data: Sequence[float]) -> dict[str, float | None]:
    """Return p50/p75/p90/p95/avg/count for a list of values.

    Sorts the input exactly once instead of re-sorting for each percentile.
    """
    s = sorted(data)
    return {
        "p50": _percentile_sorted(s, 50),
        "p75": _percentile_sorted(s, 75),
        "p90": _percentile_sorted(s, 90),
        "p95": _percentile_sorted(s, 95),
        "avg": statistics.mean(data) if data else None,
        "count": len(data),
    }
