"""PostgreSQL transaction tests for typed AI draft adoption receipts."""

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.ai.drafts.adoption import decide_draft
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.work_items.intake_draft import adopt_intake_draft
from app.models.ai_draft import AIDraft, AIDraftKind
from app.models.ai_draft_adoption import AIDraftAdoption
from app.models.executable_spec import ExecutableSpec
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import update_work_item
from app.work_items.schemas import WorkItemUpdate


@pytest.mark.asyncio
async def test_concurrent_identical_decisions_replay_one_postgres_receipt(
    pg_session, pg_session_factory
):
    owner = User(
        username=f"pg-intake-{uuid.uuid4().hex[:8]}",
        email=f"pg-intake-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(
        name=f"PG intake {uuid.uuid4().hex[:6]}",
        key=f"PI{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    draft = AIDraft(
        project_id=project.id,
        kind=AIDraftKind.intake.value,
        created_by=owner.id,
        payload={"title": "Reviewed intake", "reviewed_revision": 2},
        revision=2,
    )
    pg_session.add(draft)
    await pg_session.commit()
    owner_id, draft_id = owner.id, draft.id

    request = AIDraftDecisionRequest(
        decision="accept",
        expected_revision=2,
        operation_id="same-concurrent-operation",
    )
    barrier = asyncio.Barrier(2)
    formal_writer_calls = 0

    async def adopt_once():
        nonlocal formal_writer_calls
        async with pg_session_factory() as db:
            user = await db.get(User, owner_id)
            assert user is not None
            principal = WorkItemPrincipal(user)
            await barrier.wait()

            async def formal_writer(_db, _principal, _draft, _request):
                nonlocal formal_writer_calls
                formal_writer_calls += 1
                return [{"id": str(uuid.uuid4()), "kind": "work_item"}]

            result = await decide_draft(
                db,
                principal,
                draft_id,
                request,
                formal_writer=formal_writer,
            )
            await db.commit()
            return result

    first, second = await asyncio.gather(adopt_once(), adopt_once())
    assert formal_writer_calls == 1
    assert first["receipt_id"] == second["receipt_id"]
    assert {first["replayed"], second["replayed"]} == {False, True}

    async with pg_session_factory() as verifier:
        receipts = (
            await verifier.execute(
                select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
            )
        ).scalars().all()
        stored_draft = await verifier.get(AIDraft, draft_id)
    assert len(receipts) == 1
    assert stored_draft.status == "accepted"
    assert stored_draft.revision == 3


async def _seed_intake_for_source(pg_session):
    owner = User(
        username=f"pg-source-{uuid.uuid4().hex[:8]}",
        email=f"pg-source-{uuid.uuid4().hex[:8]}@example.test",
    )
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(
        name=f"PG source {uuid.uuid4().hex[:6]}",
        key=f"PS{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    source = WorkItem(
        project_id=project.id,
        reporter_id=owner.id,
        title="Initial source",
        description="Original source text",
    )
    pg_session.add(source)
    await pg_session.flush()
    draft = AIDraft(
        project_id=project.id,
        kind=AIDraftKind.intake.value,
        created_by=owner.id,
        payload={
            "title": "Reviewed title",
            "description": "Reviewed description",
            "type": "task",
            "priority": "medium",
            "acceptance_criteria": "Reviewed criterion",
            "raw_text": "Original source text",
            "source": {"type": "manual", "url": None, "reference": None},
            "reviewed_revision": 2,
            "scope": ["Reviewed scope"],
            "non_goals": [],
            "clarification_questions": [],
            "executable_specs": [{
                "rule_id": str(uuid.uuid4()),
                "given_clause": "a report exists",
                "when_clause": "the owner exports it",
                "then_clause": "a PDF is returned",
                "assertion_type": "manual_observation",
                "assertion_payload": {"instructions": "inspect the PDF"},
                "verification_method": "manual",
                "auto_verifiable": False,
                "origin": "human",
            }],
        },
        revision=2,
        source_ref=f"work_item:{source.id}",
        source_revision=source.revision,
    )
    pg_session.add(draft)
    await pg_session.commit()
    return owner, source.id, draft.id


@pytest.mark.asyncio
async def test_intake_adoption_updates_source_rules_and_receipt_in_postgres(
    pg_session,
):
    owner, source_id, draft_id = await _seed_intake_for_source(pg_session)
    result = await adopt_intake_draft(
        pg_session,
        WorkItemPrincipal(owner),
        draft_id,
        AIDraftDecisionRequest(
            decision="accept", expected_revision=2, operation_id="pg-reviewed-adoption"
        ),
    )
    await pg_session.commit()

    source = await pg_session.get(WorkItem, source_id)
    draft = await pg_session.get(AIDraft, draft_id)
    receipt = (
        await pg_session.execute(
            select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
        )
    ).scalar_one()
    rules = (
        await pg_session.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == source_id)
        )
    ).scalars().all()
    assert result["work_item_id"] == str(source_id)
    assert source.title == "Reviewed title"
    assert source.execution_constraints == "范围：\n- Reviewed scope"
    assert draft.status == "accepted"
    assert receipt.decision is True
    assert len(rules) == 1 and rules[0].status == "unverified"


@pytest.mark.asyncio
async def test_stale_source_rolls_back_postgres_draft_decision(pg_session):
    owner, source_id, draft_id = await _seed_intake_for_source(pg_session)
    source = await update_work_item(
        pg_session,
        WorkItemPrincipal(owner),
        source_id,
        WorkItemUpdate(description="New stakeholder decision", expected_revision=1),
        entrypoint="postgres-test",
    )
    await pg_session.commit()
    assert source.revision == 2

    with pytest.raises(HTTPException) as exc:
        await adopt_intake_draft(
            pg_session,
            WorkItemPrincipal(owner),
            draft_id,
            AIDraftDecisionRequest(
                decision="accept", expected_revision=2, operation_id="stale-source"
            ),
        )
    assert exc.value.status_code == 409
    await pg_session.rollback()

    draft = await pg_session.get(AIDraft, draft_id)
    receipt = (
        await pg_session.execute(
            select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
        )
    ).scalar_one_or_none()
    rules = (
        await pg_session.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == source_id)
        )
    ).scalars().all()
    source = await pg_session.get(WorkItem, source_id)
    assert draft.status == "pending"
    assert receipt is None
    assert rules == []
    assert source.description == "New stakeholder decision"

@pytest.mark.asyncio
@pytest.mark.parametrize('advance_revision', [True, False])
async def test_content_repair_rechecks_independently_committed_source(pg_session, pg_session_factory, advance_revision):
    from sqlalchemy import update
    from app.work_items.ai_requirement_drafts import _snapshot, ensure_generation_source_current
    owner = User(username=f'repair-{uuid.uuid4().hex[:8]}', email=f'repair-{uuid.uuid4().hex[:8]}@example.test')
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(name='Repair source', key=f'RS{uuid.uuid4().hex[:6].upper()}', owner_id=owner.id)
    pg_session.add(project)
    await pg_session.flush()
    item = WorkItem(project_id=project.id, reporter_id=owner.id, title='Original', description='Source')
    pg_session.add(item)
    await pg_session.commit()
    source = _snapshot(item)
    async with pg_session_factory() as concurrent:
        values: dict[str, object] = {'title': 'Changed externally'}
        if advance_revision:
            values['revision'] = item.revision + 1
        await concurrent.execute(update(WorkItem).where(WorkItem.id == item.id).values(**values))
        await concurrent.commit()
    with pytest.raises(HTTPException) as failure:
        await ensure_generation_source_current(pg_session, WorkItemPrincipal(owner), item.id, project.id, source, 'requirement.refine')
    assert failure.value.status_code == 409
    assert item.title == 'Changed externally'

@pytest.mark.asyncio
async def test_content_repair_rechecks_independently_disabled_feature(pg_session, pg_session_factory):
    from sqlalchemy import update
    from app.work_items.ai_requirement_drafts import _snapshot, ensure_generation_source_current
    owner = User(username=f'feature-{uuid.uuid4().hex[:8]}', email=f'feature-{uuid.uuid4().hex[:8]}@example.test')
    pg_session.add(owner)
    await pg_session.flush()
    project = Project(name='Feature toggle', key=f'FT{uuid.uuid4().hex[:6].upper()}', owner_id=owner.id)
    pg_session.add(project)
    await pg_session.flush()
    item = WorkItem(project_id=project.id, reporter_id=owner.id, title='Source')
    pg_session.add(item)
    await pg_session.commit()
    source = _snapshot(item)
    async with pg_session_factory() as concurrent:
        await concurrent.execute(update(Project).where(Project.id == project.id).values(ai_settings={'enabled_features': {'requirement.refine': False}}))
        await concurrent.commit()
    with pytest.raises(HTTPException) as failure:
        await ensure_generation_source_current(pg_session, WorkItemPrincipal(owner), item.id, project.id, source, 'requirement.refine')
    assert failure.value.status_code == 403
    assert failure.value.detail == {'code': 'ai_feature_disabled', 'feature_id': 'requirement.refine'}
