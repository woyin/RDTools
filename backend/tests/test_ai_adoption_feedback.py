"""F4: post-adoption quality feedback tests (design §4.4)."""

import json
import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.adoption_feedback import (
    AdoptionFeedbackRequest,
    get_draft_feedback,
    submit_draft_feedback,
    submit_schedule_feedback,
)
from app.models.ai_draft import AIDraft
from app.models.ai_draft_adoption import AIDraftAdoption
from app.models.ai_schedule import AIScheduleSuggestion
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserRole
from app.work_items.access import WorkItemPrincipal


async def _user(db: AsyncSession, role: str = UserRole.developer.value) -> User:
    user = User(
        username=f"fb-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        role=role,
    )
    db.add(user)
    await db.flush()
    return user


async def _member(db: AsyncSession, project: Project, role: str = "member") -> User:
    user = await _user(db)
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def _decided_draft(
    db: AsyncSession, project: Project, decider: User, *, status: str = "accepted"
) -> tuple[AIDraft, AIDraftAdoption]:
    draft = AIDraft(
        project_id=project.id,
        kind="requirement_refinement",
        created_by=decider.id,
        payload={"suggestions": {}, "clarification_questions": [], "original_values": {}},
        status=status,
        revision=2,
        prompt_version="go-min-1",
    )
    db.add(draft)
    await db.flush()
    receipt = AIDraftAdoption(
        draft_id=draft.id,
        operation_id=f"op-{uuid.uuid4().hex[:8]}",
        request_hash="0" * 64,
        decision=status == "accepted",
        decided_by=decider.id,
        created_case_ids=[],
        feedback="decision note copy",
    )
    db.add(receipt)
    await db.flush()
    return draft, receipt


@pytest.mark.asyncio
async def test_draft_feedback_requires_decided_draft(db_session, seed_project):
    reviewer = await _member(db_session, seed_project)
    draft = AIDraft(
        project_id=seed_project.id,
        kind="requirement_refinement",
        created_by=reviewer.id,
        payload={"suggestions": {}, "clarification_questions": [], "original_values": {}},
        status="pending",
        revision=1,
        prompt_version="go-min-1",
    )
    db_session.add(draft)
    await db_session.flush()

    with pytest.raises(HTTPException) as failure:
        await submit_draft_feedback(
            db_session,
            WorkItemPrincipal(reviewer),
            draft.id,
            AdoptionFeedbackRequest(usefulness="useful"),
        )
    assert failure.value.status_code == 409
    assert failure.value.detail == "请先采纳或拒绝，再提交质量反馈"


@pytest.mark.asyncio
async def test_draft_feedback_forbidden_for_other_reviewer(db_session, seed_project):
    decider = await _member(db_session, seed_project)
    other = await _member(db_session, seed_project)
    draft, receipt = await _decided_draft(db_session, seed_project, decider)

    with pytest.raises(HTTPException) as failure:
        await submit_draft_feedback(
            db_session,
            WorkItemPrincipal(other),
            draft.id,
            AdoptionFeedbackRequest(usefulness="not_useful", reason="字段太泛"),
        )
    assert failure.value.status_code == 403
    assert failure.value.detail == "只有采纳人可以提交质量反馈"
    await db_session.refresh(receipt)
    assert receipt.quality_feedback is None


@pytest.mark.asyncio
async def test_draft_feedback_admin_allowed(db_session, seed_project):
    decider = await _member(db_session, seed_project)
    admin = await _user(db_session, role=UserRole.admin.value)
    draft, receipt = await _decided_draft(db_session, seed_project, decider)

    response = await submit_draft_feedback(
        db_session,
        WorkItemPrincipal(admin),
        draft.id,
        AdoptionFeedbackRequest(usefulness="useful", reason="可直接采用"),
    )
    assert response.usefulness == "useful"
    assert response.reason == "可直接采用"
    assert response.updated_at is not None
    await db_session.refresh(receipt)
    stored = receipt.quality_feedback
    assert stored is not None
    assert stored["usefulness"] == "useful"
    # The legacy feedback column keeps its original meaning (decision note).
    assert receipt.feedback == "decision note copy"


@pytest.mark.asyncio
async def test_draft_feedback_overwrites_single_row(db_session, seed_project):
    decider = await _member(db_session, seed_project)
    draft, receipt = await _decided_draft(db_session, seed_project, decider)
    principal = WorkItemPrincipal(decider)

    first = await submit_draft_feedback(
        db_session, principal, draft.id, AdoptionFeedbackRequest(usefulness="useful")
    )
    second = await submit_draft_feedback(
        db_session,
        principal,
        draft.id,
        AdoptionFeedbackRequest(usefulness="not_useful", reason="改动太大"),
    )
    assert first.usefulness == "useful"
    assert second.usefulness == "not_useful"
    assert second.reason == "改动太大"
    await db_session.refresh(receipt)
    stored = receipt.quality_feedback
    assert stored is not None
    assert stored["usefulness"] == "not_useful"
    receipts = (
        await db_session.execute(
            select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft.id)
        )
    ).scalars().all()
    assert len(receipts) == 1


@pytest.mark.asyncio
async def test_draft_feedback_get_returns_only_own(db_session, seed_project):
    decider = await _member(db_session, seed_project)
    admin = await _user(db_session, role=UserRole.admin.value)
    draft, _receipt = await _decided_draft(db_session, seed_project, decider)
    await submit_draft_feedback(
        db_session,
        WorkItemPrincipal(decider),
        draft.id,
        AdoptionFeedbackRequest(usefulness="not_useful", reason="理由只给自己看"),
    )

    own = await get_draft_feedback(db_session, WorkItemPrincipal(decider), draft.id)
    assert own.usefulness == "not_useful"
    assert own.reason == "理由只给自己看"

    # An administrator may read the receipt but never another person's reason.
    others = await get_draft_feedback(db_session, WorkItemPrincipal(admin), draft.id)
    assert others.usefulness is None
    assert others.reason is None
    assert others.updated_at is None


def test_feedback_reason_max_length():
    ok = AdoptionFeedbackRequest(usefulness="useful", reason="理" * 200)
    assert ok.reason is not None and len(ok.reason) == 200
    with pytest.raises(ValidationError):
        AdoptionFeedbackRequest(usefulness="useful", reason="理" * 201)
    with pytest.raises(ValidationError):
        AdoptionFeedbackRequest(usefulness="maybe")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_feedback_audit_excludes_reason_body(db_session, seed_project):
    decider = await _member(db_session, seed_project)
    draft, _receipt = await _decided_draft(db_session, seed_project, decider)
    reason = "这段原因不应写进审计正文"

    await submit_draft_feedback(
        db_session,
        WorkItemPrincipal(decider),
        draft.id,
        AdoptionFeedbackRequest(usefulness="not_useful", reason=reason),
    )
    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "ai_draft.adoption_feedback",
                AuditLog.entity_id == str(draft.id),
            )
        )
    ).scalar_one()
    payload = json.loads(entry.changes)
    assert payload["usefulness"] == "not_useful"
    assert payload["reason_length"] == len(reason)
    assert payload["has_reason"] is True
    assert reason not in (entry.changes or "")


@pytest.mark.asyncio
async def test_schedule_feedback_requires_applied_suggestion(db_session, seed_project):
    reviewer = await _member(db_session, seed_project)
    sprint_id = uuid.uuid4()
    suggestion = AIScheduleSuggestion(
        sprint_id=sprint_id,
        project_id=seed_project.id,
        suggested_by=reviewer.id,
        suggestion={"plan": {"assignments": []}},
    )
    db_session.add(suggestion)
    await db_session.flush()

    with pytest.raises(HTTPException) as failure:
        await submit_schedule_feedback(
            db_session,
            WorkItemPrincipal(reviewer),
            sprint_id,
            suggestion.id,
            AdoptionFeedbackRequest(usefulness="useful"),
        )
    assert failure.value.status_code == 409
    assert failure.value.detail == "请先采纳或拒绝，再提交质量反馈"
