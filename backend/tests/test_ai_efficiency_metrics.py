"""AI efficiency metrics tests (M06, R33)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.metrics.ai_efficiency import AIEfficiencyCalculator, _ratio
from app.models.agent_run import AgentRun, AgentRunStatus
from app.models.approval import ApprovalEntityType, ApprovalRequest, ApprovalStatus
from app.models.audit_log import AuditLog
from app.models.work_item import WorkItem, WorkItemStatus


def test_ratio_deterministic_and_zero_safe():
    assert _ratio(1, 2) == 0.5
    assert _ratio(0, 0) == 0.0
    assert _ratio(3, 0) == 0.0
    assert _ratio(2, -5) == 0.0
    assert _ratio(1, 3) == 1 / 3


async def _done_item(db: AsyncSession, seed_project, seed_user) -> WorkItem:
    item = WorkItem(
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        status=WorkItemStatus.done.value,
        title=f"m06-{uuid.uuid4().hex[:6]}",
    )
    db.add(item)
    await db_session_commit(db)
    await db.refresh(item)
    return item


async def db_session_commit(db: AsyncSession):
    await db.commit()


def _transition_audit(item: WorkItem, actor_type: str, to_status: str, when: datetime):
    import json

    return AuditLog(
        user_id=None,
        action="work_item.status_transition",
        entity_type="work_item",
        entity_id=str(item.id),
        changes=json.dumps({"to_status": to_status}),
        actor_type=actor_type,
        created_at=when,
    )


@pytest.mark.asyncio
async def test_empty_project_returns_zero_rates(db_session, seed_project):
    calc = AIEfficiencyCalculator(db_session)
    summary = await calc.summary(seed_project.id, days=30)
    assert summary["autonomy_rate"]["value"] == 0.0
    assert summary["autonomy_rate"]["denominator"] == 0
    assert summary["first_pass_rate"]["value"] == 0.0
    assert summary["human_bottleneck_ratio"]["value"] == 0.0


@pytest.mark.asyncio
async def test_autonomy_rate_counts_agent_delivered_without_human_rework(
    db_session, seed_project, seed_user
):
    now = datetime.now(timezone.utc)
    # Agent-delivered item: agent transition to done, no human rework.
    good = WorkItem(
        project_id=seed_project.id, reporter_id=seed_user.id,
        status=WorkItemStatus.done.value, title="agent-done",
    )
    # Human-reworked item: human moved it back to in_progress.
    bad = WorkItem(
        project_id=seed_project.id, reporter_id=seed_user.id,
        status=WorkItemStatus.done.value, title="human-reworked",
    )
    # Human-only item: no agent involvement.
    human = WorkItem(
        project_id=seed_project.id, reporter_id=seed_user.id,
        status=WorkItemStatus.done.value, title="human-only",
    )
    db_session.add_all([good, bad, human])
    await db_session_commit(db_session)
    for it in (good, bad, human):
        await db_session.refresh(it)

    db_session.add_all([
        _transition_audit(good, "agent", "done", now),
        _transition_audit(bad, "agent", "in_progress", now),
        _transition_audit(bad, "human", "done", now),
        _transition_audit(human, "human", "done", now),
    ])
    await db_session_commit(db_session)

    calc = AIEfficiencyCalculator(db_session)
    result = await calc.autonomy_rate(seed_project.id, days=30)
    assert result["denominator"] == 3
    assert result["numerator"] == 1  # only `good` is autonomous
    assert result["value"] == round(1 / 3, 4)


@pytest.mark.asyncio
async def test_first_pass_rate_counts_attempt_one_completions(
    db_session, seed_project, seed_user
):
    db_session.add_all([
        AgentRun(goal="a", attempt=1, user_id=seed_user.id, project_id=seed_project.id, status=AgentRunStatus.completed.value),
        AgentRun(goal="b", attempt=1, user_id=seed_user.id, project_id=seed_project.id, status=AgentRunStatus.completed.value),
        AgentRun(goal="c", attempt=2, user_id=seed_user.id, project_id=seed_project.id, status=AgentRunStatus.completed.value),
        AgentRun(goal="d", attempt=1, user_id=seed_user.id, project_id=seed_project.id, status=AgentRunStatus.failed.value),
    ])
    await db_session_commit(db_session)

    calc = AIEfficiencyCalculator(db_session)
    result = await calc.first_pass_rate(seed_project.id, days=30)
    assert result["denominator"] == 3  # completed runs only
    assert result["numerator"] == 2
    assert result["value"] == round(2 / 3, 4)


@pytest.mark.asyncio
async def test_human_bottleneck_ratio_measures_approval_wait(
    db_session, seed_project, seed_user
):
    now = datetime.now(timezone.utc)
    item = WorkItem(
        project_id=seed_project.id, reporter_id=seed_user.id,
        status=WorkItemStatus.done.value, title="bottleneck",
        created_at=now - timedelta(hours=10),
        updated_at=now,
    )
    db_session.add(item)
    await db_session_commit(db_session)
    await db_session.refresh(item)

    # Approval waited 5h of the 10h lifecycle → ratio 0.5.
    db_session.add(
        ApprovalRequest(
            project_id=seed_project.id,
            entity_type=ApprovalEntityType.custom.value,
            entity_id=item.id,
            title="review approval",
            requester_id=seed_user.id,
            status=ApprovalStatus.approved.value,
            created_at=now - timedelta(hours=8),
            decided_at=now - timedelta(hours=3),
        )
    )
    await db_session_commit(db_session)

    calc = AIEfficiencyCalculator(db_session)
    result = await calc.human_bottleneck_ratio(seed_project.id, days=30)
    assert result["sample_size"] == 1
    assert result["total_seconds"] == 10 * 3600
    assert result["waiting_seconds"] == 5 * 3600
    assert result["value"] == 0.5
