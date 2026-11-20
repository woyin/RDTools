"""F5: the schedule adoption receipt must live on the real PostgreSQL schema.

SQLite never enforced the wrong foreign key, so this test is the only place
where the defect surfaces: the receipt used to be written into
draft_adoptions, whose foreign key points at test-case drafts.
"""

import uuid

import pytest
from sqlalchemy import select

from app.models.ai_schedule import AIScheduleSuggestion
from app.models.ai_schedule_adoption import AIScheduleAdoption
from app.models.project import Project
from app.models.sprint import Sprint, SprintItem
from app.models.user import User
from app.models.work_item import WorkItem
from app.sprints.assignments import apply_schedule_suggestion
from app.work_items.access import WorkItemPrincipal


@pytest.mark.asyncio
async def test_apply_writes_receipt_to_schedule_adoptions(pg_session):
    db = pg_session
    owner = User(
        username=f"pgadp-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"PGADP-{uuid.uuid4().hex[:6]}",
        key=f"G{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    sprint = Sprint(project_id=project.id, name="PG Sprint", goal=None)
    db.add(sprint)
    await db.flush()
    item = WorkItem(
        title="被排期事项",
        project_id=project.id,
        reporter_id=owner.id,
        status="ready_for_planning",
    )
    db.add(item)
    await db.flush()
    suggestion = AIScheduleSuggestion(
        project_id=project.id,
        sprint_id=sprint.id,
        suggested_by=owner.id,
        suggestion={
            "plan": {"assignments": []},
            "candidate_versions": {str(item.id): item.revision},
            "current_sprint_items": [],
        },
    )
    db.add(suggestion)
    await db.commit()

    outcome = await apply_schedule_suggestion(
        db,
        WorkItemPrincipal(owner),
        suggestion.id,
        {
            "sprint_id": str(sprint.id),
            "operation_id": "pg-apply-1",
            "assignments": [
                {"item_id": str(item.id), "assignee_id": str(owner.id)},
            ],
        },
    )
    await db.commit()

    assert len(outcome["created"]) == 1
    items = (
        await db.execute(
            select(SprintItem).where(SprintItem.sprint_id == sprint.id)
        )
    ).scalars().all()
    assert len(items) == 1

    receipt = (
        await db.execute(
            select(AIScheduleAdoption).where(
                AIScheduleAdoption.suggestion_id == suggestion.id
            )
        )
    ).scalar_one()
    assert receipt.operation_id == "pg-apply-1"
    assert receipt.created_ids == [str(items[0].id)]
    assert str(receipt.decided_by) == str(owner.id)
