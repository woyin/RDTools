"""Resumable agent step checkpoints (R10).

Before every tool call the runtime persists the normalized tool INTENT; after
the call it records the outcome. Tools are classified so a crash between
intent and result can be resumed safely:

- ``read_only``: re-execution is always safe.
- ``idempotent_write``: DB-only writes covered by the same-transaction
  governance — re-execution after a crash is verifiable and safe to retry.
- ``external_unsafe``: the outcome outside the database is unknown (PR
  created? remote side effect?) — the step is marked needs_verification and
  must NEVER be blindly replayed.

Model (LLM) calls are recorded separately from external tool calls so an
un-persisted model output is never mistaken for an executed step.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_run import AgentRunStep

CLASSIFICATION_READ_ONLY = "read_only"
CLASSIFICATION_IDEMPOTENT = "idempotent_write"
CLASSIFICATION_UNSAFE = "external_unsafe"

STATUS_INTENT = "intent_recorded"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_NEEDS_VERIFICATION = "needs_verification"

# Tools whose re-execution is safe after a crash.
READ_ONLY_TOOLS = {
    "clarify", "split", "analyze", "decompose", "generate_test_cases",
    "generate_test_plan", "acceptance_checklist", "estimate_effort",
    "detect_risks", "extract_meeting_actions", "detect_duplicates",
    "suggest_assignment", "review_code_change", "link_code",
    "read_file", "list_tree", "list_commits", "get_file_content",
    "suggest_automations",
}
# DB-only writes: governed use cases make retries verifiable.
IDEMPOTENT_WRITE_TOOLS = {
    "create_work_item", "assign_work_item", "update_work_item_status",
    "create_test_case", "plan_sprint", "create_requirement",
}
# Anything touching the outside world with unknown outcomes.
UNSAFE_TOOLS = {
    "open_pr", "drive_coding_agent",
}


def classify_tool(tool_name: str) -> str:
    """Conservative classification: unknown tools are external_unsafe."""
    if tool_name in READ_ONLY_TOOLS:
        return CLASSIFICATION_READ_ONLY
    if tool_name in IDEMPOTENT_WRITE_TOOLS:
        return CLASSIFICATION_IDEMPOTENT
    if tool_name in UNSAFE_TOOLS:
        return CLASSIFICATION_UNSAFE
    return CLASSIFICATION_UNSAFE


async def record_tool_intent(
    db: AsyncSession,
    *,
    run_id: uuid.UUID,
    index: int,
    tool: str,
    arguments_json: str,
) -> uuid.UUID:
    """Persist the normalized tool intent BEFORE the call; returns its row id."""
    step = AgentRunStep(
        run_id=run_id,
        index=index,
        tool=tool,
        arguments_json=arguments_json,
        classification=classify_tool(tool),
        step_status=STATUS_INTENT,
    )
    db.add(step)
    await db.flush()
    return step.id


async def complete_tool_intent(
    db: AsyncSession,
    checkpoint_id: uuid.UUID,
    *,
    observation: str | None,
    error: str | None,
) -> None:
    """Record the outcome for a previously persisted intent."""
    step = await db.get(AgentRunStep, checkpoint_id)
    if step is None:
        return
    step.observation = observation
    step.error = error
    step.step_status = STATUS_FAILED if error else STATUS_COMPLETED
    await db.flush()


async def mark_needs_verification(
    db: AsyncSession,
    checkpoint_id: uuid.UUID,
    *,
    note: str,
) -> None:
    """Flag an intent whose external outcome is unknown — never replay it."""
    step = await db.get(AgentRunStep, checkpoint_id)
    if step is None:
        return
    step.step_status = STATUS_NEEDS_VERIFICATION
    step.error = note
    await db.flush()


async def plan_resume(db: AsyncSession, run_id: uuid.UUID) -> dict:
    """Build the resumption plan for an interrupted run.

    Returns, per recorded step: skip (completed), re_execute (safe
    classification, outcome missing), or needs_verification (external-unsafe
    without a recorded outcome). Model-internal state is NOT claimed
    recoverable: the plan restarts the LLM dialogue with completed evidence
    replayed from the transcript.
    """
    steps = (
        await db.execute(
            select(AgentRunStep)
            .where(AgentRunStep.run_id == run_id)
            .order_by(AgentRunStep.index.asc())
        )
    ).scalars().all()

    actions = []
    for step in steps:
        if step.step_status in (STATUS_COMPLETED, STATUS_FAILED,
                                STATUS_NEEDS_VERIFICATION):
            actions.append({
                "index": step.index,
                "tool": step.tool,
                "action": "skip" if step.step_status == STATUS_COMPLETED else "needs_verification",
            })
        elif step.step_status == STATUS_INTENT:
            if step.classification in (CLASSIFICATION_READ_ONLY, CLASSIFICATION_IDEMPOTENT):
                actions.append({"index": step.index, "tool": step.tool, "action": "re_execute"})
            else:
                actions.append({"index": step.index, "tool": step.tool, "action": "needs_verification"})
        else:
            # A fully recorded step has no intent status (legacy rows): skip.
            actions.append({"index": step.index, "tool": step.tool, "action": "skip"})

    resume_index = max((a["index"] for a in actions), default=-1) + 1
    return {
        "resume_index": resume_index,
        "actions": actions,
    }
