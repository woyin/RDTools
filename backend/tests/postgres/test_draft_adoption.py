"""D19: PostgreSQL receipts, formal writes, ledger rows, and legacy adoption."""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from app.ai.decisions import project_decision_metrics
from app.ai.drafts.schemas import AIDraftDecisionRequest
from app.models.ai_decision import AIDecisionEvent
from app.models.ai_draft import AIDraft, AIDraftKind
from app.models.ai_draft_adoption import AIDraftAdoption
from app.models.draft_adoption import DraftAdoption
from app.models.project import Project
from app.models.test_case import TestCase as CaseModel
from app.models.test_case_draft import TestCaseDraft as DraftModel
from app.models.work_item import WorkItem
from app.models.user import User
from app.models.work_item import IntakeSource
from app.testing.router import _decision_request_hash
from app.testing.service import TestCaseService as CaseService
from app.work_items.access import WorkItemPrincipal
from app.work_items.intake_draft import adopt_intake_draft


async def _owner_project(db, prefix: str) -> tuple[User, Project]:
    owner = User(
        username=f"{prefix}-{uuid.uuid4().hex[:8]}",
        email=f"{prefix}-{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"{prefix} {uuid.uuid4().hex[:6]}",
        key=f"{prefix[:2].upper()}{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return owner, project


async def _reviewed_intake_draft(db, owner: User, project: Project) -> AIDraft:
    draft = AIDraft(
        project_id=project.id,
        kind=AIDraftKind.intake.value,
        created_by=owner.id,
        payload={
            "title": "D19 persisted intake",
            "description": "Reviewed description",
            "type": "task",
            "priority": "medium",
            "intent_summary": "Reviewed intent",
            "acceptance_criteria": "Reviewed criterion",
            "clarification_questions": [],
            "scope": ["Reviewed scope"],
            "non_goals": [],
            "edge_cases": [],
            "executable_specs": [],
            "source": {"type": "manual", "url": None, "reference": None},
            "raw_text": "D19 source text",
            "reviewed_revision": 1,
        },
        revision=1,
        prompt_version="d19-fixed-v1",
    )
    db.add(draft)
    await db.flush()
    return draft


@pytest.mark.asyncio
async def test_concurrent_intake_retry_creates_one_work_item_receipt_and_ledger(
    pg_session, pg_session_factory
):
    owner, project = await _owner_project(pg_session, "pg-d19")
    draft = await _reviewed_intake_draft(pg_session, owner, project)
    owner_id, project_id, draft_id = owner.id, project.id, draft.id
    await pg_session.commit()

    request = AIDraftDecisionRequest(
        decision="accept",
        expected_revision=1,
        operation_id="d19-stable-adoption-operation",
    )
    barrier = asyncio.Barrier(2)

    async def adopt_once() -> dict:
        async with pg_session_factory() as db:
            user = await db.get(User, owner_id)
            assert user is not None
            await barrier.wait()
            result = await adopt_intake_draft(
                db, WorkItemPrincipal(user), draft_id, request,
            )
            await db.commit()
            return result

    first, second = await asyncio.gather(adopt_once(), adopt_once())
    assert {first["replayed"], second["replayed"]} == {False, True}
    assert first["work_item_id"] == second["work_item_id"]

    async with pg_session_factory() as verifier:
        work_items = (await verifier.execute(
            select(WorkItem)
            .where(
                WorkItem.project_id == project_id,
                WorkItem.title == "D19 persisted intake",
            )
        )).scalars().all()
        receipts = (await verifier.execute(
            select(AIDraftAdoption).where(AIDraftAdoption.draft_id == draft_id)
        )).scalars().all()
        source_rows = (await verifier.execute(
            select(IntakeSource).where(IntakeSource.work_item_id == uuid.UUID(first["work_item_id"]))
        )).scalars().all()
        ledger = (await verifier.execute(
            select(AIDecisionEvent).where(
                AIDecisionEvent.subject_type == "ai_draft",
                AIDecisionEvent.subject_id == draft_id,
            )
        )).scalars().all()
        metrics = await project_decision_metrics(verifier, project_id)

    assert len(work_items) == len(receipts) == len(source_rows) == len(ledger) == 1
    assert receipts[0].created_case_ids == [first["work_item_id"]]
    assert metrics["decision_count"] == metrics["accepted_count"] == 1
    assert metrics["by_task_type"]["intake"]["decision_count"] == 1


@pytest.mark.asyncio
async def test_legacy_test_case_adoption_without_operation_id_remains_supported(pg_session):
    owner, project = await _owner_project(pg_session, "pg-legacy")
    requirement = WorkItem(
        project_id=project.id,
        title="Legacy client source",
        type="story",
        requirement_kind="functional",
        reporter_id=owner.id,
        revision=1,
    )
    pg_session.add(requirement)
    await pg_session.flush()
    item_id = uuid.uuid4().hex
    draft = DraftModel(
        project_id=project.id,
        work_item_id=requirement.id,
        suggested_by=owner.id,
        test_type="functional",
        payload={"test_cases": [{
            "item_id": item_id,
            "title": "D19 legacy adoption",
            "steps": "Open the page",
            "expected_result": "The page opens",
        }]},
        revision=1,
    )
    pg_session.add(draft)
    await pg_session.flush()

    # The pre-idempotency client omitted operation_id; the optional request
    # fields remain compatible while the formal write and ledger still land.
    response = await CaseService(pg_session).adopt_draft(
        WorkItemPrincipal(owner), draft.id, expected_revision=1,
    )
    await pg_session.commit()
    response_case_id = response.adopted_case_ids[0]

    case = await pg_session.get(CaseModel, response_case_id)
    stored_draft = await pg_session.get(DraftModel, draft.id)
    receipt = (await pg_session.execute(
        select(DraftAdoption).where(DraftAdoption.draft_id == draft.id)
    )).scalar_one()
    ledger = (await pg_session.execute(
        select(AIDecisionEvent).where(
            AIDecisionEvent.subject_type == "test_case_draft",
            AIDecisionEvent.subject_id == draft.id,
        )
    )).scalars().all()

    assert case is not None and case.title == "D19 legacy adoption"
    assert stored_draft is not None and stored_draft.accepted is True
    assert receipt.operation_id is None and receipt.decision is True
    assert receipt.created_case_ids == [str(response_case_id)]
    assert len(ledger) == 1 and ledger[0].decision == "accepted"


@pytest.mark.asyncio
async def test_test_case_receipt_retry_returns_the_same_formal_ids(pg_session):
    owner, project = await _owner_project(pg_session, "pg-replay")
    requirement = WorkItem(
        project_id=project.id,
        title="Receipt replay source",
        type="story",
        requirement_kind="functional",
        reporter_id=owner.id,
        revision=1,
    )
    pg_session.add(requirement)
    await pg_session.flush()
    draft = DraftModel(
        project_id=project.id,
        work_item_id=requirement.id,
        suggested_by=owner.id,
        test_type="functional",
        payload={"test_cases": [{
            "item_id": "stable-item",
            "title": "D19 receipt replay",
            "steps": "Run the check",
            "expected_result": "The check passes",
        }]},
        revision=1,
    )
    pg_session.add(draft)
    await pg_session.flush()
    draft_id = draft.id

    operation_id = "d19-replay-operation"
    request_hash = _decision_request_hash(draft_id, "adopt", None, 1)
    service = CaseService(pg_session)
    first = await service.adopt_draft(
        WorkItemPrincipal(owner), draft_id, operation_id=operation_id,
        expected_revision=1, request_hash=request_hash,
    )
    await pg_session.commit()
    replay = await service.adopt_draft(
        WorkItemPrincipal(owner), draft_id, operation_id=operation_id,
        expected_revision=1, request_hash=request_hash,
    )
    await pg_session.commit()

    formal_cases = (await pg_session.execute(
        select(CaseModel).where(
            CaseModel.project_id == project.id,
            CaseModel.title == "D19 receipt replay",
        )
    )).scalars().all()
    receipts = (await pg_session.execute(
        select(DraftAdoption).where(
            DraftAdoption.draft_id == draft_id,
            DraftAdoption.operation_id == operation_id,
        )
    )).scalars().all()
    ledger = (await pg_session.execute(
        select(AIDecisionEvent).where(
            AIDecisionEvent.subject_type == "test_case_draft",
            AIDecisionEvent.subject_id == draft_id,
        )
    )).scalars().all()

    assert replay.replayed is True
    assert replay.receipt_id == first.receipt_id
    assert replay.adopted_case_ids == first.adopted_case_ids
    assert len(formal_cases) == len(receipts) == len(ledger) == 1
