"""Measure core project-management handlers on a rollback-only PostgreSQL fixture.

Example (dedicated test database):
    RDTOOLS_DATABASE__URL=postgresql+asyncpg://... uv run python scripts/benchmark_core.py

The first-hit value is the first request after the synthetic fixture is seeded;
it is not a claim that PostgreSQL's operating-system or buffer cache was cold.
Warm P50/P95 use fresh ORM state per sample. Direct handler timing excludes HTTP
network and browser rendering, but includes handler/service work and SQL queries.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import statistics
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from datetime import date
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  # Register all SQLAlchemy models.
from app.core.permissions import ensure_project_permission
from evals.artifacts import require_artifact_path, timestamped_prefix
from app.models.permission import PermissionAction, PermissionResource
from app.projects.workload import project_workload
from app.reports.management import build_project_management_report
from app.search.router import rql_search_work_items
from app.search.schemas import RqlSearchRequest
from app.work_items.router import get_project_board, get_work_item, rank_work_item
from app.work_items.schemas import WorkItemRankRequest
from scripts.seed_perf import seed_performance_dataset


Operation = Callable[[], Awaitable[Any]]


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _memory_gib() -> float | None:
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
        return round((pages * page_size) / (1024**3), 2)
    except (AttributeError, OSError, ValueError):
        return None


async def _timed(
    session: AsyncSession,
    operation: Operation,
    query_counter: list[int],
) -> tuple[float, int, int | None]:
    # Simulate request-scoped ORM identity maps while keeping the seeded
    # fixture objects' scalar identifiers available to the benchmark closures.
    session.expunge_all()
    session.info.pop("rdtools_permission_cache", None)
    query_counter[0] = 0
    started = time.perf_counter()
    result = await operation()
    elapsed_ms = (time.perf_counter() - started) * 1000
    # Include Pydantic response serialization in the direct-handler measurement.
    if hasattr(result, "model_dump"):
        result.model_dump()
    count = len(result) if isinstance(result, (list, tuple)) else None
    if count is None:
        rows = getattr(result, "items", None)
        if isinstance(rows, list):
            count = len(rows)
        elif hasattr(result, "model_dump"):
            count = 1
    return elapsed_ms, query_counter[0], count


async def benchmark(
    database_url: str,
    *,
    project_count: int,
    item_count: int,
    sprint_count: int,
    iterations: int,
) -> dict[str, Any]:
    if not database_url.startswith("postgresql"):
        raise ValueError("此基准要求 PostgreSQL，请通过 --database-url 或 RDTOOLS_DATABASE__URL 指定")
    engine = create_async_engine(database_url, pool_pre_ping=True)
    query_counter = [0]

    def count_query(*_args: object) -> None:
        query_counter[0] += 1

    event.listen(engine.sync_engine, "before_cursor_execute", count_query)
    try:
        Session = async_sessionmaker(engine, expire_on_commit=False)
        async with Session() as session:
            try:
                dataset = await seed_performance_dataset(
                    session,
                    project_count=project_count,
                    item_count=item_count,
                    sprint_count=sprint_count,
                )
                postgres_version = str(
                    await session.scalar(text("SELECT version()"))
                ).splitlines()[0]
                focus_items = dataset.items
                rank_target = focus_items[-1]
                rank_anchor = focus_items[0]
                rank_revision = [rank_target.revision]
                rank_before_anchor = [True]

                async def search() -> Any:
                    return await rql_search_work_items(
                        RqlSearchRequest(
                            rql=f"project = {dataset.project.key}",
                            page=1,
                            page_size=25,
                        ),
                        db=session,
                        current_user=dataset.user,
                    )

                async def board() -> Any:
                    return await get_project_board(
                        project=dataset.project.key,
                        view="auto",
                        db=session,
                        current_user=dataset.user,
                    )

                async def backlog() -> Any:
                    return await get_project_board(
                        project=dataset.project.key,
                        view="backlog",
                        db=session,
                        current_user=dataset.user,
                    )

                async def detail() -> Any:
                    return await get_work_item(
                        focus_items[len(focus_items) // 2].id,
                        db=session,
                        current_user=dataset.user,
                    )

                async def rank() -> Any:
                    before_id = rank_anchor.id if rank_before_anchor[0] else None
                    after_id = None if rank_before_anchor[0] else rank_anchor.id
                    result = await rank_work_item(
                        rank_target.id,
                        WorkItemRankRequest(
                            before_id=before_id,
                            after_id=after_id,
                            expected_revision=rank_revision[0],
                        ),
                        db=session,
                        current_user=dataset.user,
                    )
                    rank_revision[0] += 1
                    rank_before_anchor[0] = not rank_before_anchor[0]
                    return result

                async def workload() -> Any:
                    await ensure_project_permission(
                        session,
                        dataset.user,
                        dataset.project.id,
                        PermissionResource.work_items,
                        PermissionAction.view,
                    )
                    await ensure_project_permission(
                        session,
                        dataset.user,
                        dataset.project.id,
                        PermissionResource.sprints,
                        PermissionAction.view,
                    )
                    return await project_workload(
                        session,
                        project_id=dataset.project.id,
                        user=dataset.user,
                        date_from=date(2026, 9, 1),
                        date_to=date(2026, 10, 1),
                        as_of=date(2026, 10, 1),
                    )

                async def management_report() -> Any:
                    await ensure_project_permission(
                        session,
                        dataset.user,
                        dataset.project.id,
                        PermissionResource.projects,
                        PermissionAction.view,
                    )
                    return await build_project_management_report(
                        session,
                        project_id=dataset.project.id,
                        user=dataset.user,
                        date_from=date(2026, 9, 1),
                        date_to=date(2026, 10, 1),
                        as_of=date(2026, 10, 1),
                    )

                operations: dict[str, Operation] = {
                    "rql_search": search,
                    "board_active_sprint_500": board,
                    "backlog": backlog,
                    "work_item_detail": detail,
                    "work_item_rank": rank,
                    "people_workload_report": workload,
                    "management_report": management_report,
                }
                results: dict[str, Any] = {}
                for name, operation in operations.items():
                    first_hit_ms, first_hit_queries, first_hit_rows = await _timed(
                        session, operation, query_counter
                    )
                    samples: list[float] = []
                    query_counts: list[int] = []
                    result_counts: list[int] = []
                    for _ in range(iterations):
                        duration, queries, rows = await _timed(
                            session, operation, query_counter
                        )
                        samples.append(duration)
                        query_counts.append(queries)
                        if rows is not None:
                            result_counts.append(rows)
                    measured_counts = sorted(set(result_counts))
                    if len(measured_counts) > 1 or (
                        first_hit_rows is not None
                        and measured_counts
                        and first_hit_rows != measured_counts[0]
                    ):
                        raise RuntimeError(f"{name} returned an unstable row count: {measured_counts}")
                    results[name] = {
                        "first_hit_ms": round(first_hit_ms, 2),
                        "first_hit_queries": first_hit_queries,
                        "rows_returned": first_hit_rows,
                        "warm_p50_ms": round(statistics.median(samples), 2),
                        "warm_p95_ms": round(_percentile(samples, 0.95), 2),
                        "warm_median_queries": int(statistics.median(query_counts)),
                        "warm_max_queries": max(query_counts),
                        "iterations": iterations,
                    }

                targets = {
                    "rql_search": 500,
                    "board_active_sprint_500": 800,
                    "backlog": 800,
                    "work_item_detail": 300,
                    "work_item_rank": 150,
                    "people_workload_report": 800,
                    "management_report": 800,
                }
                expected_rows = {
                    "rql_search": 25,
                    "board_active_sprint_500": 500,
                    "backlog": 400,
                }
                for name, expected_count in expected_rows.items():
                    if results[name]["rows_returned"] != expected_count:
                        raise RuntimeError(
                            f"{name} returned {results[name]['rows_returned']} rows, expected {expected_count}"
                        )
                for name, target_ms in targets.items():
                    results[name]["p95_target_ms"] = target_ms
                    results[name]["p95_target_met"] = results[name]["warm_p95_ms"] < target_ms

                return {
                    "machine": {
                        "platform": platform.platform(),
                        "processor": platform.processor() or platform.machine(),
                        "logical_cpus": os.cpu_count(),
                        "memory_gib": _memory_gib(),
                        "postgres": postgres_version,
                    },
                    "dataset": {
                        "project_count": dataset.project_count,
                        "work_item_count": dataset.item_count,
                        "sprint_count": dataset.sprint_count,
                        "focus_project_key": dataset.project.key,
                        "focus_project_item_count": len(dataset.items),
                        "active_board_cards": 500,
                        "logged_hours_rows": dataset.item_count,
                    },
                    "protocol": {
                        "concurrency": 1,
                        "warm_iterations_per_operation": iterations,
                        "cache_note": "first_hit_ms is the first handler call after seeding, not a forced cold database cache; warm samples expire ORM state and reuse PostgreSQL's normal caches",
                        "timing_note": "direct FastAPI handler timing includes response model construction/serialization, excludes HTTP network and browser rendering",
                        "transaction_note": "all seed and rank changes are in one transaction rolled back at exit",
                    },
                    "operations": results,
                }
            finally:
                await session.rollback()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_query)
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.environ.get("RDTOOLS_DATABASE__URL", ""),
        help="PostgreSQL async URL; defaults to RDTOOLS_DATABASE__URL",
    )
    parser.add_argument("--projects", type=int, default=5)
    parser.add_argument("--items", type=int, default=5_000)
    parser.add_argument("--sprints", type=int, default=20)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--output", type=str, default="", help="JSON 报告路径（默认只打印；输出路径必须位于 eval-artifacts/）")
    args = parser.parse_args()
    if args.iterations < 20:
        parser.error("--iterations 至少为 20 才能报告稳定的 P95")

    result = asyncio.run(
        benchmark(
            args.database_url,
            project_count=args.projects,
            item_count=args.items,
            sprint_count=args.sprints,
            iterations=args.iterations,
        )
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    print(rendered)
    output_path = require_artifact_path(Path(args.output)) if args.output else timestamped_prefix("core-benchmark").with_suffix(".json")
    output_path = require_artifact_path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(rendered + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
