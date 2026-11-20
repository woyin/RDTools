"""F3: acceptance evidence needs real PostgreSQL to prove lock and CAS.

SQLite serialises writers, so the compare-and-set path and the unique
fingerprint race cannot be observed there. These tests use two independent
connections over the explicit throwaway database (``tests/postgres/conftest``).
"""

import asyncio
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.team import ProjectMember
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.work_item_evidence import WorkItemAcceptanceEvidence
from app.models.project import Project
from app.work_items.acceptance_evidence import (
    AcceptanceEvidenceCreate,
    create_acceptance_evidence,
)
from app.work_items.access import WorkItemPrincipal


async def _seed(db, revision: int = 1):
    """One human owner with edit rights on a project that holds one item."""
    owner = User(
        username=f"pgev-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"PGEV-{uuid.uuid4().hex[:6]}",
        key=f"E{uuid.uuid4().hex[:5].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=owner.id, role="owner"))
    item = WorkItem(
        title="验收证据并发事项",
        project_id=project.id,
        reporter_id=owner.id,
        status="ready_for_planning",
        revision=revision,
    )
    db.add(item)
    await db.commit()
    return owner, project, item


def _payload(revision: int, sha: str = "abc1234") -> AcceptanceEvidenceCreate:
    return AcceptanceEvidenceCreate(
        expected_revision=revision,
        kind="commit",
        sha=sha,
    )


@pytest.fixture
def second_session(pg_engine):
    factory = async_sessionmaker(pg_engine, expire_on_commit=False)
    return factory


@pytest.mark.asyncio
async def test_cas_waits_for_the_lock_and_rejects_the_stale_revision(
    pg_session, second_session
):
    """A concurrent bump must block the save, not slip through a read snapshot."""
    owner, project, item = await _seed(pg_session)

    async with second_session() as writer:
        transaction = await writer.begin()
        await writer.execute(
            text("SELECT revision FROM work_items WHERE id = :id FOR UPDATE"),
            {"id": item.id},
        )
        await writer.execute(
            text("UPDATE work_items SET revision = 2 WHERE id = :id"),
            {"id": item.id},
        )

        async with async_sessionmaker(pg_session.bind, expire_on_commit=False)() as racer:
            attempt = asyncio.create_task(
                create_acceptance_evidence(
                    racer, WorkItemPrincipal(user=owner), item.id, _payload(1)
                )
            )
            await asyncio.sleep(0.2)  # let the racer reach the row lock
            assert not attempt.done(), "the save must block on the locked row"
            await transaction.commit()
            with pytest.raises(HTTPException) as rejected:
                await attempt
            assert rejected.value.status_code == 409
            assert rejected.value.detail == "事项已更新，请刷新后确认当前版本"
            await racer.rollback()

    stored = await pg_session.scalar(
        select(func.count()).select_from(WorkItemAcceptanceEvidence)
    )
    assert stored == 0, "a rejected save must not leave a row behind"


@pytest.mark.asyncio
async def test_concurrent_duplicate_saves_keep_one_row(pg_session, second_session):
    """Two connections saving the same payload must end with exactly one row."""
    owner, project, item = await _seed(pg_session)
    principal = WorkItemPrincipal(user=owner)

    async def save():
        async with second_session() as session:
            try:
                row, created = await create_acceptance_evidence(
                    session, principal, item.id, _payload(1)
                )
                await session.commit()
                return str(row.id), created
            except Exception as error:  # pragma: no cover - failure path
                await session.rollback()
                raise AssertionError(f"duplicate save escaped: {error!r}") from error

    first, seconds = await asyncio.gather(save(), save())
    assert first[0] == seconds[0], "both calls must resolve to the same row"
    assert sorted([first[1], seconds[1]]) == [False, True]

    stored = await pg_session.scalar(
        select(func.count()).select_from(WorkItemAcceptanceEvidence)
    )
    assert stored == 1


@pytest.mark.asyncio
async def test_same_content_in_a_newer_revision_is_a_new_row(pg_session):
    """The fingerprint carries the revision, so a re-confirmation appends."""
    owner, project, item = await _seed(pg_session, revision=2)
    principal = WorkItemPrincipal(user=owner)
    first, created_first = await create_acceptance_evidence(
        pg_session, principal, item.id, _payload(2)
    )
    await pg_session.commit()
    assert created_first is True

    await pg_session.execute(
        text("UPDATE work_items SET revision = 3 WHERE id = :id"), {"id": item.id}
    )
    await pg_session.commit()
    second, created_second = await create_acceptance_evidence(
        pg_session, principal, item.id, _payload(3, sha="abc1234")
    )
    await pg_session.commit()

    assert created_second is True, "an old row must not satisfy a new revision"
    assert first.id != second.id
    rows = (await pg_session.scalars(
        select(WorkItemAcceptanceEvidence).order_by(
            WorkItemAcceptanceEvidence.work_item_revision
        )
    )).all()
    assert [row.work_item_revision for row in rows] == [2, 3]