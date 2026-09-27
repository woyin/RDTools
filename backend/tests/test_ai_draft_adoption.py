"""Typed AI draft shared adoption base tests (D08)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.drafts.adoption import decide_draft, ensure_same_project
from app.ai.drafts.schemas import AIDraftCreate, AIDraftDecisionRequest
from app.models.ai_draft import AIDraft, AIDraftKind, AIDraftStatus
from app.models.ai_decision import AIDecisionEvent
from app.models.ai_draft_adoption import AIDraftAdoption
from app.models.project import Project
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


async def _world(db: AsyncSession, payload: dict, kind: AIDraftKind = AIDraftKind.intake):
    owner = User(
        username=f"d8-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"D8-{uuid.uuid4().hex[:6]}",
        key=f"D{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db_session_project(db, project)
    draft = AIDraft(
        project_id=project.id,
        kind=kind.value,
        created_by=owner.id,
        payload=payload,
        source_ref=None,
    )
    db.add(draft)
    await db.flush()
    return owner, project, draft


async def db_session_project(db: AsyncSession, project: Project) -> None:
    await db.flush()


def _create_ok() -> None:
    """Schema-level validation samples."""


def test_payload_validation_requires_kind_fields():
    ok = AIDraftCreate(
        kind=AIDraftKind.intake,
        project_id=uuid.uuid4(),
        payload={"title": "x"},
    )
    ok.validate_payload()  # no raise

    bad = AIDraftCreate(
        kind=AIDraftKind.schedule,
        project_id=uuid.uuid4(),
        payload={"title": "x"},  # schedule needs items
    )
    with pytest.raises(ValueError, match="缺少字段"):
        bad.validate_payload()


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        AIDraftCreate(
            kind="mystery",  # type: ignore[arg-type]
            project_id=uuid.uuid4(),
            payload={},
        )


@pytest.mark.asyncio
async def test_decide_accept_runs_formal_writer_once(db_session, seed_user, seed_project):
    """采纳：正式写入器执行一次，回执+台账同事务，草稿关闭。"""
    owner, project, draft = await _world(db_session, {"title": "x"})
    principal = WorkItemPrincipal(owner)

    created_refs = []

    async def writer(db, principal, draft, request):
        created_refs.append({"id": uuid.uuid4(), "kind": draft.kind})
        return created_refs

    outcome = await decide_draft(
        db_session,
        principal,
        draft.id,
        AIDraftDecisionRequest(decision="accept", expected_revision=1),
        formal_writer=writer,
    )
    await db_session.commit()

    assert outcome["replayed"] is False
    assert len(created_refs) == 1
    receipt = await db_session.get(AIDraftAdoption, outcome["receipt_id"])
    assert receipt is not None and receipt.draft_id == draft.id

    loaded = await db_session.get(AIDraft, draft.id)
    assert loaded.status == AIDraftStatus.accepted.value
    assert loaded.revision == 2

    # Second decision attempt is rejected.
    with pytest.raises(HTTPException) as exc:
        await decide_draft(
            db_session,
            principal,
            draft.id,
            AIDraftDecisionRequest(decision="reject", expected_revision=2),
            formal_writer=writer,
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_idempotent_operation_returns_original_receipt(db_session, seed_user):
    owner, project, draft = await _world(db_session, {"title": "x"})
    principal = WorkItemPrincipal(owner)

    async def writer(db, principal, draft, request):
        return [{"id": uuid.uuid4(), "kind": draft.kind}]

    request = AIDraftDecisionRequest(
        decision="accept", expected_revision=1, operation_id="op-d8"
    )
    first = await decide_draft(db_session, principal, draft.id, request, formal_writer=writer)
    await db_session.commit()
    second = await decide_draft(db_session, principal, draft.id, request, formal_writer=writer)
    assert second["replayed"] is True
    assert second["receipt_id"] == first["receipt_id"]
    ledger_events = list((await db_session.scalars(select(AIDecisionEvent).where(
        AIDecisionEvent.subject_type == "ai_draft",
        AIDecisionEvent.subject_id == draft.id,
    ))).all())
    assert len(ledger_events) == 1
    event = ledger_events[0]
    assert event.project_id == project.id
    assert event.generation_batch_id == draft.id
    assert event.task_type == draft.kind
    assert event.prompt_version == draft.prompt_version
    assert event.generated_at == draft.created_at

    # Same key, different content: refused.
    clash = AIDraftDecisionRequest(
        decision="reject", expected_revision=1, operation_id="op-d8"
    )
    with pytest.raises(HTTPException) as exc:
        await decide_draft(db_session, principal, draft.id, clash, formal_writer=writer)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_formal_writer_failure_rolls_back_decision(db_session, seed_user, monkeypatch):
    owner, project, draft = await _world(db_session, {"title": "x"})
    draft_id = draft.id  # capture before any rollback expires the instance
    await db_session.commit()  # persist the seed; only the decision rolls back
    principal = WorkItemPrincipal(owner)

    async def boom(db, principal, draft, request):
        raise RuntimeError("formal write failed")

    with pytest.raises(RuntimeError):
        await decide_draft(
            db_session,
            principal,
            draft.id,
            AIDraftDecisionRequest(decision="accept", expected_revision=1),
            formal_writer=boom,
        )
    await db_session.rollback()

    loaded = await db_session.get(AIDraft, draft_id)
    await db_session.refresh(loaded)
    assert loaded.status == AIDraftStatus.pending.value


def test_ensure_same_project_rejects_cross_references():
    project = uuid.uuid4()
    ensure_same_project(project, project_id=project)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        ensure_same_project(uuid.uuid4(), project_id=project)
    assert exc.value.status_code == 422
