"""AI decision ledger service: write, query, aggregate, transactional."""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.decisions import (
    decision_summary,
    list_decisions,
    project_decision_metrics,
    record_decision,
)
from app.models.ai_draft import AIDraft
from app.models.ai_decision import AIDecisionEvent
from app.models.project import Project
from app.models.test_case_draft import TestCaseDraft as PersistedTestCaseDraft
from app.models.user import User


@pytest.mark.asyncio
async def test_record_and_list_decisions(db_session: AsyncSession, seed_user):
    subject = uuid.uuid4()
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=subject,
        decision="accepted",
        user_id=seed_user.id,
    )
    await record_decision(
        db_session,
        subject_type="test_case_draft",
        subject_id=uuid.uuid4(),
        decision="rejected",
        user_id=seed_user.id,
    )

    events = await list_decisions(db_session)
    assert len(events) == 2

    only_schedule = await list_decisions(db_session, subject_type="schedule_suggestion")
    assert len(only_schedule) == 1
    assert only_schedule[0].decision == "accepted"
    assert str(only_schedule[0].subject_id) == str(subject)

    by_subject = await list_decisions(db_session, subject_id=subject)
    assert len(by_subject) == 1


@pytest.mark.asyncio
async def test_record_decision_rejects_unknown_value(db_session: AsyncSession):
    with pytest.raises(ValueError):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision="maybe",
        )


@pytest.mark.asyncio
async def test_decision_summary_counts(db_session: AsyncSession):
    for decision in ("accepted", "accepted", "rejected", "modified"):
        await record_decision(
            db_session,
            subject_type="schedule_suggestion",
            subject_id=uuid.uuid4(),
            decision=decision,
        )
    summary = await decision_summary(db_session, subject_type="schedule_suggestion")
    assert summary == {"accepted": 2, "rejected": 1, "modified": 1}


@pytest.mark.asyncio
async def test_ledger_is_transactional_with_caller(db_session: AsyncSession):
    await record_decision(
        db_session,
        subject_type="schedule_suggestion",
        subject_id=uuid.uuid4(),
        decision="accepted",
    )
    await db_session.rollback()

    remaining = (await db_session.execute(select(AIDecisionEvent))).scalars().all()
    assert remaining == []


@pytest.mark.asyncio
async def test_project_metrics_scope_project_dedupe_decisions_and_exclude_pending_from_adoption(
    db_session: AsyncSession, seed_user, seed_project,
):
    now = datetime.now(UTC).replace(tzinfo=None)
    accepted = AIDraft(
        project_id=seed_project.id,
        kind="intake",
        created_by=seed_user.id,
        payload={"title": "Accepted"},
        prompt_version="intake-v3",
        status="accepted",
        created_at=now - timedelta(seconds=120),
    )
    pending = AIDraft(
        project_id=seed_project.id,
        kind="intake",
        created_by=seed_user.id,
        payload={"title": "Pending"},
        prompt_version="intake-v3",
        status="pending",
    )
    legacy_closed = PersistedTestCaseDraft(
        project_id=seed_project.id,
        suggested_by=seed_user.id,
        test_type="functional",
        payload={"test_cases": []},
        accepted=True,
        prompt_version="unknown",
    )
    other_project = Project(
        name="Other", key=f"O{uuid.uuid4().hex[:6].upper()}", owner_id=seed_user.id,
    )
    db_session.add_all([accepted, pending, legacy_closed, other_project])
    await db_session.flush()

    metadata = {
        "project_id": seed_project.id,
        "task_type": "intake",
        "generation_batch_id": accepted.id,
        "generated_at": accepted.created_at,
        "prompt_version": "intake-v3",
    }
    for _ in range(2):
        await record_decision(
            db_session,
            subject_type="ai_draft",
            subject_id=accepted.id,
            decision="accepted",
            **metadata,
        )
    other_draft = AIDraft(
        project_id=other_project.id,
        kind="intake",
        created_by=seed_user.id,
        payload={"title": "Private"},
        prompt_version="other-v1",
        status="accepted",
    )
    db_session.add(other_draft)
    await db_session.flush()
    await record_decision(
        db_session,
        subject_type="ai_draft",
        subject_id=other_draft.id,
        decision="rejected",
        project_id=other_project.id,
        task_type="intake",
        generation_batch_id=other_draft.id,
        generated_at=other_draft.created_at,
        prompt_version="other-v1",
    )
    # Legacy ledger entries have no project and cannot be assigned by guesswork.
    await record_decision(
        db_session,
        subject_type="legacy_unknown",
        subject_id=uuid.uuid4(),
        decision="accepted",
    )

    metrics = await project_decision_metrics(db_session, seed_project.id)

    assert metrics["generated_count"] == 3
    assert metrics["decision_count"] == 1
    assert metrics["accepted_count"] == 1
    assert metrics["rejected_count"] == metrics["modified_count"] == 0
    assert metrics["pending_count"] == 1
    assert metrics["unclassified_count"] == 1
    assert metrics["adoption_denominator"] == 1
    assert metrics["adoption_rate"] == 1.0
    assert metrics["latency_sample_count"] == 1
    assert 110 <= metrics["mean_decision_latency_seconds"] <= 150
    assert str(accepted.id) in metrics["by_generation_batch"]
    assert metrics["by_task_type"]["intake"]["decision_count"] == 1
    assert metrics["by_prompt_version"]["intake-v3"]["decision_count"] == 1
    assert "other-v1" not in metrics["by_prompt_version"]


@pytest.mark.asyncio
async def test_project_metrics_empty_samples_are_null_and_api_checks_project_access(
    db_session: AsyncSession, app_client, seed_user, seed_project,
):
    empty = Project(
        name="Empty", key=f"E{uuid.uuid4().hex[:6].upper()}", owner_id=seed_user.id,
    )
    outsider = User(
        username=f"outsider-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add_all([empty, outsider])
    await db_session.flush()
    private_project = Project(
        name="Private", key=f"R{uuid.uuid4().hex[:6].upper()}", owner_id=outsider.id,
    )
    db_session.add(private_project)
    await db_session.flush()

    metrics = await project_decision_metrics(db_session, empty.id)
    assert metrics["generated_count"] == 0
    assert metrics["decision_count"] == 0
    assert metrics["pending_count"] == 0
    assert metrics["adoption_rate"] is None
    assert metrics["adoption_denominator"] == 0
    assert metrics["decision_rate"] is None
    assert metrics["mean_decision_latency_seconds"] is None
    assert metrics["p50_decision_latency_seconds"] is None
    assert metrics["latency_sample_count"] == 0

    async with AsyncClient(
        transport=ASGITransport(app=app_client), base_url="http://test",
    ) as client:
        visible = await client.get(
            "/api/v1/ai/decision-metrics", params={"project_id": str(seed_project.id)},
        )
        hidden = await client.get(
            "/api/v1/ai/decision-metrics", params={"project_id": str(private_project.id)},
        )
    assert visible.status_code == 200
    assert visible.json()["project_id"] == str(seed_project.id)
    assert hidden.status_code == 403
