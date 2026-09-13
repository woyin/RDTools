"""Resumable agent step checkpoint tests (R10).

A crash between "intent persisted" and "result recorded" must be resumable:
safe tools re-execute, external-unsafe tools are flagged for verification,
and an un-persisted model output is never treated as an executed step.
"""

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.execution.checkpoints import (
    STATUS_COMPLETED,
    STATUS_INTENT,
    STATUS_NEEDS_VERIFICATION,
    classify_tool,
    complete_tool_intent,
    mark_needs_verification,
    plan_resume,
    record_tool_intent,
)
from app.models.agent_run import AgentRun, AgentRunStep, AgentRunStatus
from app.models.project import Project
from app.models.user import User


async def _run(db: AsyncSession):
    owner = User(
        username=f"ck-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"CK-{uuid.uuid4().hex[:6]}",
        key=f"CK{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    run = AgentRun(
        project_id=project.id, user_id=owner.id, goal="checkpointed run",
        status=AgentRunStatus.running.value,
    )
    db.add(run)
    await db.flush()
    return run



@pytest.mark.asyncio
async def test_intent_recorded_before_execution_has_no_result(db_session):
    """Crash right after the intent: the step exists but is NOT executed."""
    run = await _run(db_session)

    checkpoint_id = await record_tool_intent(
        db_session,
        run_id=run.id, index=0, tool="read_file",
        arguments_json=json.dumps({"path": "src/a.py"}),
    )

    row = await db_session.get(AgentRunStep, checkpoint_id)
    assert row.step_status == STATUS_INTENT
    assert row.observation is None
    assert row.classification == "read_only"


@pytest.mark.asyncio
async def test_completed_intent_records_observation(db_session):
    run = await _run(db_session)
    checkpoint_id = await record_tool_intent(
        db_session, run_id=run.id, index=0, tool="read_file",
        arguments_json="{}",
    )
    await complete_tool_intent(db_session, checkpoint_id, observation="file body", error=None)

    row = await db_session.get(AgentRunStep, checkpoint_id)
    assert row.step_status == STATUS_COMPLETED
    assert row.observation == "file body"


def test_classification_is_conservative():
    assert classify_tool("read_file") == "read_only"
    assert classify_tool("create_work_item") == "idempotent_write"
    # open_pr touches the outside world: never blindly replayed.
    assert classify_tool("open_pr") == "external_unsafe"
    assert classify_tool("drive_coding_agent") == "external_unsafe"
    # Unknown tools default to the safest class.
    assert classify_tool("brand_new_tool") == "external_unsafe"


@pytest.mark.asyncio
async def test_resume_plan_reexecutes_safe_and_verifies_unsafe(db_session):
    run = await _run(db_session)

    # Step 0: read-only intent, no outcome (crashed) -> re-execute.
    await record_tool_intent(
        db_session, run_id=run.id, index=0, tool="read_file", arguments_json="{}"
    )
    # Step 1: open_pr intent, no outcome (crashed) -> needs_verification.
    await record_tool_intent(
        db_session, run_id=run.id, index=1, tool="open_pr", arguments_json="{}"
    )
    # Step 2: completed write.
    checkpoint2 = await record_tool_intent(
        db_session, run_id=run.id, index=2, tool="create_work_item", arguments_json="{}"
    )
    await complete_tool_intent(
        db_session, checkpoint2, observation="created", error=None
    )

    plan = await plan_resume(db_session, run.id)
    actions = {a["index"]: a["action"] for a in plan["actions"]}
    assert actions[0] == "re_execute"
    assert actions[1] == "needs_verification"
    assert actions[2] == "skip"
    assert plan["resume_index"] == 3


@pytest.mark.asyncio
async def test_unpersisted_model_output_is_not_marked_executed(db_session):
    """An intent that never completed must not look executed afterwards."""
    run = await _run(db_session)
    checkpoint_id = await record_tool_intent(
        db_session, run_id=run.id, index=0, tool="create_test_case",
        arguments_json="{}",
    )
    plan = await plan_resume(db_session, run.id)
    assert plan["actions"][0]["action"] == "re_execute"

    # Only an explicit completion marks it done.
    await complete_tool_intent(
        db_session, checkpoint_id, observation="ok", error=None
    )
    plan2 = await plan_resume(db_session, run.id)
    assert plan2["actions"][0]["action"] == "skip"


@pytest.mark.asyncio
async def test_mark_needs_verification_records_note(db_session):
    run = await _run(db_session)
    checkpoint_id = await record_tool_intent(
        db_session, run_id=run.id, index=0, tool="open_pr", arguments_json="{}"
    )
    await mark_needs_verification(db_session, checkpoint_id, note="PR 状态未知")

    row = await db_session.get(AgentRunStep, checkpoint_id)
    assert row.step_status == STATUS_NEEDS_VERIFICATION
    assert "PR 状态未知" in (row.error or "")
