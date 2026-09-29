"""Direct tests for app.ai.context.AIContextManager.

Covers the cache-hit path, sprint context building (missing and existing
sprints), invalidation, and statistics aggregation.
"""

import uuid
from datetime import date

import pytest
import pytest_asyncio

from app.ai.context import AIContextManager
from app.models.sprint import Sprint, SprintItem
from app.models.work_item import WorkItem


@pytest_asyncio.fixture
async def seeded_project(db_session, seed_project, seed_user):
    """Seed two work items, two requirements, and a sprint with one item."""
    db_session.add_all(
        [
            WorkItem(
                project_id=seed_project.id,
                title="任务一",
                type="task",
                status="in_progress",
                priority="high",
                due_date=date(2026, 2, 1),
                completion_percentage=10.0,
            ),
            WorkItem(
                project_id=seed_project.id,
                title="任务二",
                type="bug",
                status="done",
                priority="low",
            ),
            # JR-M08: requirements are requirement-kind work items.
            WorkItem(
                project_id=seed_project.id,
                title="需求一",
                type="story",
                requirement_kind="functional",
                status="needs_triage",
                priority="medium",
                reporter_id=seed_user.id,
                revision=1,
            ),
            WorkItem(
                project_id=seed_project.id,
                title="需求二",
                type="story",
                requirement_kind="functional",
                status="needs_triage",
                priority="high",
                reporter_id=seed_user.id,
                revision=1,
            ),
        ]
    )
    sprint = Sprint(
        project_id=seed_project.id,
        name="S1",
        goal="目标",
        status="active",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 14),
    )
    db_session.add(sprint)
    await db_session.flush()
    # JR-M09: sprint items are membership rows; points live on the work item.
    wi = WorkItem(
        title="条目一",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        type="task",
        status="needs_triage",
        story_points=2,
    )
    db_session.add(wi)
    await db_session.flush()
    db_session.add(SprintItem(sprint_id=sprint.id, work_item_id=wi.id))
    await db_session.flush()
    await db_session.refresh(sprint)
    return sprint


@pytest.mark.asyncio
async def test_build_context_structure_and_statistics(db_session, seeded_project):
    mgr = AIContextManager()
    ctx = await mgr.get_project_context(db_session, seeded_project.project_id)

    assert ctx["project_id"] == str(seeded_project.project_id)
    # JR-M09: the sprint membership item is a real WorkItem now.
    assert len(ctx["work_items"]) == 3
    assert len(ctx["requirements"]) == 2
    assert len(ctx["sprints"]) == 1

    stats = ctx["statistics"]
    assert stats["work_item_count"] == 3
    assert stats["requirement_count"] == 2
    assert stats["sprint_count"] == 1
    assert stats["work_item_status_counts"] == {
        "in_progress": 1,
        "done": 1,
        "needs_triage": 1,
    }
    assert stats["requirement_status_counts"] == {"needs_triage": 2}

    wi_with_date = next(
        w for w in ctx["work_items"] if w["title"] == "任务一"
    )
    assert wi_with_date["due_date"] == "2026-02-01"
    assert wi_with_date["completion_percentage"] == 10.0
    assert ctx["sprints"][0]["start_date"] == "2026-01-01"


@pytest.mark.asyncio
async def test_project_context_cache_hit(db_session, seeded_project):
    mgr = AIContextManager()
    first = await mgr.get_project_context(db_session, seeded_project.project_id)
    second = await mgr.get_project_context(db_session, seeded_project.project_id)
    assert first is second


@pytest.mark.asyncio
async def test_invalidate_specific_and_all(db_session, seeded_project):
    mgr = AIContextManager()
    project_id = seeded_project.project_id

    first = await mgr.get_project_context(db_session, project_id)
    mgr.invalidate(project_id)
    rebuilt = await mgr.get_project_context(db_session, project_id)
    assert rebuilt is not first

    mgr.invalidate()  # flush all entries
    assert mgr._cache == {}


@pytest.mark.asyncio
async def test_invalidate_unknown_project_is_noop(db_session):
    mgr = AIContextManager()
    mgr.invalidate(uuid.uuid4())  # must not raise


@pytest.mark.asyncio
async def test_sprint_context_missing_sprint(db_session):
    mgr = AIContextManager()
    ctx = await mgr.get_sprint_context(db_session, uuid.uuid4())
    assert ctx == {}


@pytest.mark.asyncio
async def test_sprint_context_found(db_session, seeded_project):
    mgr = AIContextManager()
    ctx = await mgr.get_sprint_context(db_session, seeded_project.id)

    assert ctx["sprint"]["name"] == "S1"
    assert ctx["sprint"]["goal"] == "目标"
    assert ctx["sprint"]["status"] == "active"
    assert ctx["sprint"]["start_date"] == "2026-01-01"
    assert ctx["sprint"]["end_date"] == "2026-01-14"
    assert len(ctx["items"]) == 1
    assert ctx["items"][0]["title"] == "条目一"
    assert ctx["items"][0]["story_points"] == 2


@pytest.mark.asyncio
async def test_sprint_context_null_dates(db_session, seed_project):
    sprint = Sprint(project_id=seed_project.id, name="NoDates", status="planning")
    db_session.add(sprint)
    await db_session.flush()

    mgr = AIContextManager()
    ctx = await mgr.get_sprint_context(db_session, sprint.id)
    assert ctx["sprint"]["start_date"] is None
    assert ctx["sprint"]["end_date"] is None
    assert ctx["items"] == []
