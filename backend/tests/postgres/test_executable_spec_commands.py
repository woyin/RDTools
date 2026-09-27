"""Independent-session concurrency for governed spec mutations (I02)."""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from app.models.audit_log import AuditLog
from app.models.executable_spec import ExecutableSpec
from app.models.project import Project
from app.models.user import User
from app.models.work_item import WorkItem
from app.models.work_item_spec_operation import WorkItemSpecOperation
from app.work_items.access import WorkItemPrincipal
from app.work_items.spec_commands import (
    replace_executable_specs,
)
from app.work_items.specs import (
    ExecutableSpecSetReplaceRequest,
    executable_spec_set_hash,
)
from app.work_items.status import WorkItemStatusConflict


async def _seed_spec_target(pg_session):
    user = User(
        username=f"spec-owner-{uuid.uuid4().hex[:8]}",
        email=f"spec-owner-{uuid.uuid4().hex}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name=f"spec-project-{uuid.uuid4().hex[:6]}",
        key=f"SP{uuid.uuid4().hex[:6].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.flush()
    item = WorkItem(project_id=project.id, reporter_id=user.id, title="Concurrent spec set")
    pg_session.add(item)
    await pg_session.commit()
    return user.id, item.id


def _request(operation_id: str, then_clause: str) -> ExecutableSpecSetReplaceRequest:
    return ExecutableSpecSetReplaceRequest(
        expected_work_item_revision=1,
        expected_rule_set_hash=executable_spec_set_hash([]),
        operation_id=operation_id,
        specs=[{"then_clause": then_clause}],
    )


@pytest.mark.asyncio
async def test_concurrent_rule_set_replacements_have_one_winner_and_no_partial_set(
    pg_session, pg_session_factory
):
    user_id, item_id = await _seed_spec_target(pg_session)

    async def replace(operation_id: str, text: str):
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            try:
                result = await replace_executable_specs(
                    db,
                    WorkItemPrincipal(user),
                    item_id,
                    _request(operation_id, text),
                    entrypoint="postgres-test",
                )
                await db.commit()
                return result
            except WorkItemStatusConflict:
                await db.rollback()
                return None

    results = await asyncio.gather(
        replace("parallel-writer-a", "writer A result"),
        replace("parallel-writer-b", "writer B result"),
    )
    assert sum(result is not None for result in results) == 1

    async with pg_session_factory() as check:
        item = await check.get(WorkItem, item_id)
        rules = (await check.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == item_id)
        )).scalars().all()
        receipts = (await check.execute(
            select(WorkItemSpecOperation).where(WorkItemSpecOperation.work_item_id == item_id)
        )).scalars().all()
        audit = (await check.execute(
            select(AuditLog).where(
                AuditLog.entity_id == str(item_id),
                AuditLog.action == "work_item.specs_replace",
            )
        )).scalars().all()

    assert item.revision == 2
    assert len(rules) == 1
    assert rules[0].then_clause in {"writer A result", "writer B result"}
    assert len(receipts) == 1
    assert len(audit) == 1


@pytest.mark.asyncio
async def test_concurrent_replay_of_same_operation_returns_one_receipt(
    pg_session, pg_session_factory
):
    user_id, item_id = await _seed_spec_target(pg_session)

    async def replace_once():
        async with pg_session_factory() as db:
            user = await db.get(User, user_id)
            result = await replace_executable_specs(
                db,
                WorkItemPrincipal(user),
                item_id,
                _request("same-parallel-operation", "one accepted rule"),
                entrypoint="postgres-test",
            )
            await db.commit()
            return result

    first, replay = await asyncio.gather(replace_once(), replace_once())
    assert first.model_dump(mode="json") == replay.model_dump(mode="json")
    assert first.work_item_revision == 2
    async with pg_session_factory() as check:
        rules = (await check.execute(
            select(ExecutableSpec).where(ExecutableSpec.work_item_id == item_id)
        )).scalars().all()
        receipts = (await check.execute(
            select(WorkItemSpecOperation).where(WorkItemSpecOperation.work_item_id == item_id)
        )).scalars().all()
        audit = (await check.execute(
            select(AuditLog).where(
                AuditLog.entity_id == str(item_id),
                AuditLog.action == "work_item.specs_replace",
            )
        )).scalars().all()
    assert len(rules) == len(receipts) == len(audit) == 1
