"""Benchmark the 100-item Work Item status transition on PostgreSQL.

The benchmark runs inside one transaction and rolls it back, so it does not
leave benchmark users, projects, or Work Items in the target database.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
import uuid
from statistics import quantiles

from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401  # Register all SQLAlchemy models.
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.status import change_work_items_status


async def benchmark(database_url: str, item_count: int, iterations: int) -> tuple[float, float, int]:
    if not database_url.startswith("postgresql"):
        raise ValueError("此基准要求 PostgreSQL，请通过 --database-url 或 RDTOOLS_DATABASE__URL 指定")

    engine = create_async_engine(database_url, pool_pre_ping=True)
    query_counts: list[int] = []
    query_count = 0

    def count_query(*_args) -> None:
        nonlocal query_count
        query_count += 1

    event.listen(engine.sync_engine, "before_cursor_execute", count_query)
    try:
        Session = async_sessionmaker(engine, expire_on_commit=False)
        async with Session() as session:
            try:
                user = User(
                    username=f"benchmark-{uuid.uuid4().hex[:10]}",
                    email=f"benchmark-{uuid.uuid4().hex[:10]}@example.test",
                )
                session.add(user)
                await session.flush()
                project = Project(
                    name="Status benchmark",
                    key=f"BM{uuid.uuid4().hex[:8].upper()}",
                    owner_id=user.id,
                )
                session.add(project)
                await session.flush()
                items = [
                    WorkItem(
                        title=f"Benchmark item {index}",
                        project_id=project.id,
                        reporter_id=user.id,
                        status=WorkItemStatus.needs_triage.value,
                    )
                    for index in range(item_count)
                ]
                session.add_all(items)
                await session.flush()

                durations: list[float] = []
                for _ in range(iterations):
                    query_count = 0
                    expected_revisions = {item.id: item.revision for item in items}
                    started = time.perf_counter()
                    await change_work_items_status(
                        session,
                        user,
                        [item.id for item in items],
                        WorkItemStatus.needs_review.value,
                        expected_revisions=expected_revisions,
                    )
                    durations.append((time.perf_counter() - started) * 1000)
                    query_counts.append(query_count)

                    # The next iteration changes back to the original state;
                    # this keeps every measured transition on the same path.
                    for item in items:
                        item.status = WorkItemStatus.needs_triage.value
                        item.revision += 1
                    await session.flush()

                ordered = sorted(durations)
                p50 = ordered[len(ordered) // 2]
                p95 = quantiles(ordered, n=20, method="inclusive")[18]
                return p50, p95, max(query_counts)
            finally:
                # The benchmark is intentionally read/write isolated from the
                # target database; never commit its fixture rows.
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
    parser.add_argument("--items", type=int, default=100)
    parser.add_argument("--iterations", type=int, default=20)
    args = parser.parse_args()
    if args.items < 1 or args.iterations < 2:
        parser.error("--items 必须大于 0，--iterations 至少为 2")

    p50, p95, max_queries = asyncio.run(
        benchmark(args.database_url, args.items, args.iterations)
    )
    print(f"items={args.items} iterations={args.iterations} p50_ms={p50:.2f} p95_ms={p95:.2f} max_queries={max_queries}")
    if p95 > 300:
        raise SystemExit("性能门槛失败：p95 必须不超过 300ms")
    if max_queries > 12:
        raise SystemExit("性能门槛失败：批量状态流转出现疑似 N+1 查询")


if __name__ == "__main__":
    main()
