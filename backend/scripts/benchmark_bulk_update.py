"""Benchmark the mixed-field bulk update endpoint (POST /work-items/bulk).

This exercises the per-row permission check and per-row workflow validation
that dominate real bulk edits by a non-owner project member.  Like the
status benchmark it runs inside one transaction and rolls everything back.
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
from app.models.team import MemberRole, ProjectMember
from app.models.user import User
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.work_item import WorkItem, WorkItemStatus
from app.work_items.router import bulk_operations
from app.work_items.schemas import BulkOperationRequest, BulkUpdateItem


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
                suffix = uuid.uuid4().hex[:10]
                owner = User(username=f"bulk-owner-{suffix}", email=f"bulk-owner-{suffix}@example.test")
                member = User(username=f"bulk-member-{suffix}", email=f"bulk-member-{suffix}@example.test")
                session.add_all([owner, member])
                await session.flush()
                project = Project(
                    name="Bulk update benchmark",
                    key=f"BU{uuid.uuid4().hex[:8].upper()}",
                    owner_id=owner.id,
                )
                session.add(project)
                await session.flush()
                session.add(ProjectMember(project_id=project.id, user_id=member.id, role=MemberRole.member.value))
                for from_status, to_status in (
                    (WorkItemStatus.needs_triage.value, WorkItemStatus.needs_review.value),
                    (WorkItemStatus.needs_review.value, WorkItemStatus.needs_triage.value),
                ):
                    session.add(
                        WorkflowTransition(
                            project_id=project.id,
                            entity_type=WorkflowEntityType.work_item.value,
                            name=f"{from_status}->{to_status}",
                            from_status=from_status,
                            to_status=to_status,
                        )
                    )
                items = [
                    WorkItem(
                        title=f"Bulk item {index}",
                        project_id=project.id,
                        reporter_id=owner.id,
                        status=WorkItemStatus.needs_triage.value,
                    )
                    for index in range(item_count)
                ]
                session.add_all(items)
                await session.flush()

                durations: list[float] = []
                for step in range(iterations):
                    next_status = (
                        WorkItemStatus.needs_review
                        if step % 2 == 0
                        else WorkItemStatus.needs_triage
                    )
                    request = BulkOperationRequest(
                        update=[
                            BulkUpdateItem(id=item.id, status=next_status)
                            for item in items
                        ]
                    )
                    query_count = 0
                    started = time.perf_counter()
                    response = await bulk_operations(request, db=session, current_user=member)
                    durations.append((time.perf_counter() - started) * 1000)
                    query_counts.append(query_count)
                    if response.errors:
                        raise RuntimeError(f"批量更新出现错误: {response.errors}")
                    if len(response.updated) != item_count:
                        raise RuntimeError("批量更新未覆盖全部事项")

                    # Reset for the next iteration's opposite transition.
                    for item in items:
                        item.status = WorkItemStatus.needs_triage.value
                        item.revision += 1
                    await session.flush()

                ordered = sorted(durations)
                p50 = ordered[len(ordered) // 2]
                p95 = quantiles(ordered, n=20, method="inclusive")[18]
                return p50, p95, max(query_counts)
            finally:
                # Never commit benchmark fixture rows.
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
    parser.add_argument("--items", type=int, default=50)
    parser.add_argument("--iterations", type=int, default=20)
    args = parser.parse_args()
    if args.items < 1 or args.iterations < 2:
        parser.error("--items 必须大于 0，--iterations 至少为 2")

    p50, p95, max_queries = asyncio.run(
        benchmark(args.database_url, args.items, args.iterations)
    )
    print(
        f"items={args.items} iterations={args.iterations} "
        f"p50_ms={p50:.2f} p95_ms={p95:.2f} max_queries={max_queries}"
    )


if __name__ == "__main__":
    main()
