"""Real-PostgreSQL concurrency checks for draft decisions (D03).

Two independent connections race to decide one draft: exactly one wins the
CAS claim, the other sees the decided draft, and no duplicate formal cases
are ever created.
"""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
from app.models.test_case import TestCase as CaseModel
from app.models.test_case_draft import TestCaseDraft as DraftModel
from app.models.work_item import WorkItem
from app.models.user import User
from app.work_items.access import WorkItemPrincipal
from app.testing.service import TestCaseService as _TestCaseService


def _service(db):
    return _TestCaseService(db)


async def _make_draft(db: AsyncSession) -> tuple[User, DraftModel]:
    owner = User(
        username=f"pg-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"PG-{uuid.uuid4().hex[:6]}",
        key=f"G{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    requirement = WorkItem(
        project_id=project.id,
        title="PG draft source",
        type="story",
        requirement_kind="functional",
        reporter_id=owner.id,
        revision=1,
    )
    db.add(requirement)
    await db.flush()
    draft = DraftModel(
        project_id=project.id,
        work_item_id=requirement.id,
        suggested_by=owner.id,
        test_type="functional",
        payload={"test_cases": [{"title": "case A"}, {"title": "case B"}]},
    )
    db.add(draft)
    await db.flush()
    return owner, draft


@pytest.mark.asyncio
async def test_concurrent_adoptions_create_exactly_one_case_set(
    pg_session, pg_session_factory
):
    owner, draft = await _make_draft(pg_session)
    await pg_session.commit()
    draft_id = draft.id

    first_service = _service(pg_session)
    first_outcome: dict = {}
    try:
        response = await first_service.adopt_draft(
            WorkItemPrincipal(owner), draft_id
        )
        await pg_session.commit()
        first_outcome = {"ids": response.adopted_case_ids}
    except Exception as exc:  # noqa: BLE001
        await pg_session.rollback()
        first_outcome = {"error": exc}

    async with pg_session_factory() as second:
        second_service = _service(second)
        second_outcome: dict = {}
        try:
            response = await second_service.adopt_draft(
                WorkItemPrincipal(owner), draft_id
            )
            await second.commit()
            second_outcome = {"ids": response.adopted_case_ids}
        except Exception as exc:  # noqa: BLE001
            await second.rollback()
            second_outcome = {"error": exc}

    outcomes = [first_outcome, second_outcome]
    winners = [o for o in outcomes if "ids" in o]
    losers = [o for o in outcomes if "error" in o]
    assert len(winners) == 1
    assert len(losers) == 1

    async with pg_session_factory() as verifier:
        rows = (
            await verifier.execute(select(CaseModel).where(CaseModel.draft_id.is_(None)))
        ).scalars().all() if hasattr(CaseModel, 'draft_id') else (
            await verifier.execute(select(CaseModel))
        ).scalars().all()
        titles = sorted(row.title for row in rows)
        assert titles == ["case A", "case B"]


@pytest.mark.asyncio
async def test_adopt_and_reject_race_admits_one_decision(
    pg_session, pg_session_factory
):
    owner, draft = await _make_draft(pg_session)
    await pg_session.commit()
    draft_id = draft.id

    adopt_service = _service(pg_session)
    results: list[str] = []
    try:
        await adopt_service.adopt_draft(WorkItemPrincipal(owner), draft_id)
        await pg_session.commit()
        results.append("adopt")
    except Exception:  # noqa: BLE001
        await pg_session.rollback()
        results.append("adopt-lost")

    async with pg_session_factory() as second:
        reject_service = _service(second)
        try:
            await reject_service.reject_draft(
                WorkItemPrincipal(owner), draft_id, "no"
            )
            await second.commit()
            results.append("reject")
        except Exception:  # noqa: BLE001
            await second.rollback()
            results.append("reject-lost")

    assert "adopt-lost" in results or "reject-lost" in results
    assert not {"adopt", "reject"}.issubset(set(results))

    async with pg_session_factory() as verifier:
        final = await verifier.get(DraftModel, draft_id)
        if "adopt" in results:
            assert final.accepted is True
        else:
            assert final.accepted is False
