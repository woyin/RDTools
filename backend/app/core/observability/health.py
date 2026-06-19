"""Health check endpoint logic.

Provides ``check_health`` which performs a database connectivity check
and aggregates system status information.
"""

from __future__ import annotations

import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.observability.health")

# Module-level start time for uptime tracking
_start_time: float = time.time()


async def check_db_connectivity(session: AsyncSession) -> tuple[bool, float]:
    """Check database connectivity with a simple SELECT.

    Returns:
        Tuple of (is_healthy, response_time_seconds).
    """
    start = time.perf_counter()
    try:
        result = await session.execute(text("SELECT 1"))
        result.scalar()
        return True, time.perf_counter() - start
    except Exception as exc:
        logger.error("Database health check failed: %s", exc, exc_info=True)
        return False, time.perf_counter() - start


async def check_health(session: AsyncSession | None = None) -> dict[str, Any]:
    """Aggregate health status.

    Args:
        session: Optional async DB session. If provided, a DB connectivity
            check is performed. If None, DB check is skipped.

    Returns:
        Dict with status, version, uptime, and component-level health.
    """
    components: dict[str, Any] = {}

    if session is not None:
        db_healthy, db_time = await check_db_connectivity(session)
        components["database"] = {
            "status": "healthy" if db_healthy else "unhealthy",
            "response_time_ms": round(db_time * 1000, 2),
        }

    # Overall status is degraded if any component is unhealthy.
    # When no components are checked, default to healthy.
    overall_healthy = all(
        c.get("status") == "healthy" for c in components.values()
    ) if components else True

    return {
        # Keep "ok" for backward compatibility; "status" is now "ok" or "degraded"
        "status": "ok" if overall_healthy else "degraded",
        "uptime_seconds": round(time.time() - _start_time, 2),
        "components": components,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
