"""Unit and persistence tests for the Work Item status use cases."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import event

from app.models.team import Team
from app.models.user import User, UserRole
from app.models.workflow import WorkflowEntityType, WorkflowTransition
from app.models.work_item import WorkItem, WorkItemStatus
from app.models.project import Project
from app.work_items.status import (
    BatchStatusTransitionRejected,
    WorkItemStatusConflict,
    WorkItemStatusNotFound,
    WorkItemStatusRejected,
    change_work_item_status,
    change_work_items_status,
)


async def _make_item(db_session, seed_user, seed_project, *, status="needs_triage"):
    item = WorkItem(
        title=f"Status item {uuid.uuid4().hex[:8]}",
        project_id=seed_project.id,
        reporter_id=seed_user.id,
        status=status,
    )
    db_session.add(item)
    await db_session.flush()
    await db_session.refresh(item)
    return item


@pytest.mark.asyncio
async def test_single_use_case_changes_status_and_revision(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project)
    previous_revision = item.revision

    updated = await change_work_item_status(
        db_session,
        seed_user,
        item.id,
        WorkItemStatus.needs_review.value,
        expected_revision=item.revision,
    )

    assert updated.status == WorkItemStatus.needs_review.value
    assert updated.revision == previous_revision + 1


@pytest.mark.asyncio
async def test_single_use_case_rejects_invalid_transition(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project, status="done")

    with pytest.raises(WorkItemStatusRejected, match="不允许从 done 流转到 in_progress"):
        await change_work_item_status(
            db_session, seed_user, item.id, WorkItemStatus.in_progress.value
        )

    assert item.status == WorkItemStatus.done.value
    assert item.revision == 1


@pytest.mark.asyncio
async def test_single_use_case_rejects_stale_revision(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project)

    with pytest.raises(WorkItemStatusConflict):
        await change_work_item_status(
            db_session,
            seed_user,
            item.id,
            WorkItemStatus.needs_review.value,
            expected_revision=999,
        )

    assert item.status == WorkItemStatus.needs_triage.value
    assert item.revision == 1


@pytest.mark.asyncio
async def test_single_use_case_reports_missing_item(db_session, seed_user):
    with pytest.raises(WorkItemStatusNotFound):
        await change_work_item_status(
            db_session, seed_user, uuid.uuid4(), WorkItemStatus.needs_review.value
        )


@pytest.mark.asyncio
async def test_single_use_case_reports_deleted_item_without_revision(
    db_session, seed_user
):
    item = WorkItem(
        id=uuid.uuid4(),
        title="Deleted status item",
        reporter_id=seed_user.id,
        status=WorkItemStatus.needs_triage.value,
    )

    with pytest.raises(WorkItemStatusNotFound):
        await change_work_item_status(
            db_session,
            seed_user,
            item.id,
            WorkItemStatus.needs_review.value,
            work_item=item,
            check_permission=False,
        )


@pytest.mark.asyncio
async def test_single_use_case_accepts_project_workflow_override(
    db_session, seed_user, seed_project
):
    transition = WorkflowTransition(
        project_id=seed_project.id,
        entity_type=WorkflowEntityType.work_item.value,
        name="直接完成",
        from_status=WorkItemStatus.needs_triage.value,
        to_status=WorkItemStatus.done.value,
        is_active=True,
    )
    db_session.add(transition)
    item = await _make_item(db_session, seed_user, seed_project)

    updated = await change_work_item_status(
        db_session, seed_user, item.id, WorkItemStatus.done.value
    )

    assert updated.status == WorkItemStatus.done.value


@pytest.mark.asyncio
async def test_batch_accepts_project_workflow_override(
    db_session, seed_user, seed_project
):
    transition = WorkflowTransition(
        project_id=seed_project.id,
        entity_type=WorkflowEntityType.work_item.value,
        name="批量直接完成",
        from_status=WorkItemStatus.needs_triage.value,
        to_status=WorkItemStatus.done.value,
        is_active=True,
    )
    db_session.add(transition)
    item = await _make_item(db_session, seed_user, seed_project)

    updated = await change_work_items_status(
        db_session, seed_user, [item.id], WorkItemStatus.done.value
    )

    assert updated[0].status == WorkItemStatus.done.value


@pytest.mark.asyncio
async def test_batch_accepts_team_workflow_override(db_session, seed_user):
    team = Team(name="Status Team", key=f"ST-{uuid.uuid4().hex[:8]}")
    db_session.add(team)
    await db_session.flush()
    db_session.add(
        WorkflowTransition(
            team_id=team.id,
            entity_type=WorkflowEntityType.work_item.value,
            name="团队直接完成",
            from_status=WorkItemStatus.needs_triage.value,
            to_status=WorkItemStatus.done.value,
            is_active=True,
        )
    )
    item = WorkItem(
        title="Team status item",
        team_id=team.id,
        reporter_id=seed_user.id,
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()

    updated = await change_work_items_status(
        db_session, seed_user, [item.id], WorkItemStatus.done.value
    )

    assert updated[0].status == WorkItemStatus.done.value


@pytest.mark.asyncio
async def test_batch_success_is_ordered_and_uses_one_update(
    db_session, seed_user, seed_project
):
    items = [
        await _make_item(db_session, seed_user, seed_project),
        await _make_item(db_session, seed_user, seed_project),
    ]
    expected_revisions = {item.id: item.revision for item in items}

    updated = await change_work_items_status(
        db_session,
        seed_user,
        [items[1].id, items[0].id],
        WorkItemStatus.needs_review.value,
        expected_revisions=expected_revisions,
    )

    assert [item.id for item in updated] == [items[1].id, items[0].id]
    assert all(item.status == WorkItemStatus.needs_review.value for item in updated)
    assert all(item.revision == 2 for item in updated)


@pytest.mark.asyncio
async def test_batch_preflight_is_atomic_when_one_transition_is_invalid(
    db_session, seed_user, seed_project
):
    valid = await _make_item(db_session, seed_user, seed_project)
    invalid = await _make_item(db_session, seed_user, seed_project, status="done")

    with pytest.raises(BatchStatusTransitionRejected) as raised:
        await change_work_items_status(
            db_session,
            seed_user,
            [valid.id, invalid.id],
            WorkItemStatus.in_progress.value,
        )

    assert {failure.work_item_id for failure in raised.value.failures} == {invalid.id}
    assert valid.status == WorkItemStatus.needs_triage.value
    assert invalid.status == WorkItemStatus.done.value
    assert valid.revision == invalid.revision == 1


@pytest.mark.asyncio
async def test_batch_rejects_duplicate_and_empty_requests(
    db_session, seed_user, seed_project
):
    item = await _make_item(db_session, seed_user, seed_project)

    with pytest.raises(BatchStatusTransitionRejected) as duplicate:
        await change_work_items_status(
            db_session,
            seed_user,
            [item.id, item.id],
            WorkItemStatus.needs_review.value,
        )
    assert duplicate.value.failures[0].work_item_id == item.id

    with pytest.raises(BatchStatusTransitionRejected) as empty:
        await change_work_items_status(
            db_session, seed_user, [], WorkItemStatus.needs_review.value
        )
    assert empty.value.failures[0].reason == "批量请求至少需要一个事项"


@pytest.mark.asyncio
async def test_batch_allows_same_status_and_admin_unscoped_item(
    db_session, seed_user
):
    seed_user.role = UserRole.admin.value
    item = WorkItem(
        title="Admin status item",
        reporter_id=uuid.uuid4(),
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()

    updated = await change_work_items_status(
        db_session,
        seed_user,
        [item.id],
        WorkItemStatus.needs_triage.value,
    )

    assert updated[0].status == WorkItemStatus.needs_triage.value


@pytest.mark.asyncio
async def test_batch_preflight_reports_all_revision_conflicts_without_writes(
    db_session, seed_user, seed_project
):
    first = await _make_item(db_session, seed_user, seed_project)
    second = await _make_item(db_session, seed_user, seed_project)

    with pytest.raises(BatchStatusTransitionRejected) as raised:
        await change_work_items_status(
            db_session,
            seed_user,
            [first.id, second.id],
            WorkItemStatus.needs_review.value,
            expected_revisions={first.id: 0, second.id: 999},
        )

    assert raised.value.has_revision_conflict
    assert {failure.work_item_id for failure in raised.value.failures} == {
        first.id,
        second.id,
    }
    assert first.status == second.status == WorkItemStatus.needs_triage.value


@pytest.mark.asyncio
async def test_batch_missing_item_is_reported_after_authorization(
    db_session, seed_user, seed_project
):
    missing_id = uuid.uuid4()
    existing = await _make_item(db_session, seed_user, seed_project)

    with pytest.raises(BatchStatusTransitionRejected) as raised:
        await change_work_items_status(
            db_session,
            seed_user,
            [existing.id, missing_id],
            WorkItemStatus.needs_review.value,
        )

    assert [(failure.work_item_id, failure.code) for failure in raised.value.failures] == [
        (missing_id, "not_found")
    ]
    assert existing.status == WorkItemStatus.needs_triage.value


@pytest.mark.asyncio
async def test_batch_permission_failure_does_not_disclose_item_details(
    db_session, seed_user, seed_project
):
    other_user = User(
        username=f"other-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(other_user)
    await db_session.flush()
    item = WorkItem(
        title="Private status item",
        reporter_id=other_user.id,
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()

    with pytest.raises(HTTPException) as raised:
        await change_work_items_status(
            db_session,
            seed_user,
            [item.id],
            WorkItemStatus.needs_review.value,
        )

    assert raised.value.status_code == 403
    assert str(item.id) not in str(raised.value.detail)


@pytest.mark.asyncio
async def test_single_permission_failure_does_not_disclose_item_details(
    db_session, seed_user
):
    item = WorkItem(
        title="Private single status item",
        reporter_id=uuid.uuid4(),
        status=WorkItemStatus.needs_triage.value,
    )
    db_session.add(item)
    await db_session.flush()

    with pytest.raises(HTTPException) as raised:
        await change_work_item_status(
            db_session, seed_user, item.id, WorkItemStatus.needs_review.value
        )

    assert raised.value.status_code == 403
    assert str(item.id) not in str(raised.value.detail)


class _FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None

    def scalars(self):
        return self

    def all(self):
        return self.rows


class _RacingSession:
    def __init__(self, item):
        self.item = item
        self.execute_count = 0
        self.rolled_back = False

    async def execute(self, statement):
        self.execute_count += 1
        if self.execute_count == 1:
            return _FakeResult([self.item])
        return _FakeResult([])

    async def rollback(self):
        self.rolled_back = True


@pytest.mark.asyncio
async def test_batch_rolls_back_when_write_loses_a_race(seed_user):
    item = WorkItem(
        id=uuid.uuid4(),
        title="Racing status item",
        reporter_id=seed_user.id,
        status=WorkItemStatus.needs_triage.value,
        revision=1,
    )
    db = _RacingSession(item)

    with pytest.raises(BatchStatusTransitionRejected) as raised:
        await change_work_items_status(
            db,
            seed_user,
            [item.id],
            WorkItemStatus.needs_review.value,
            expected_revisions={item.id: item.revision},
        )

    assert db.rolled_back
    assert raised.value.has_revision_conflict


@pytest.mark.asyncio
async def test_batch_query_count_does_not_grow_with_item_count(
    db_session, seed_user, seed_project
):
    projects = [seed_project]
    for index in range(9):
        project = Project(
            name=f"Status benchmark project {index}",
            key=f"Q{uuid.uuid4().hex[:8].upper()}",
            owner_id=seed_user.id,
        )
        db_session.add(project)
        projects.append(project)
    await db_session.flush()
    items = [
        WorkItem(
            title=f"Query count item {index}",
            project_id=projects[index % len(projects)].id,
            reporter_id=seed_user.id,
            status=WorkItemStatus.needs_triage.value,
        )
        for index in range(100)
    ]
    db_session.add_all(items)
    await db_session.flush()
    for item in items:
        await db_session.refresh(item)
    queries: list[str] = []
    bind = db_session.sync_session.bind

    def count_query(*args):
        queries.append(args[2])

    event.listen(bind, "before_cursor_execute", count_query)
    try:
        updated = await change_work_items_status(
            db_session,
            seed_user,
            [item.id for item in items],
            WorkItemStatus.needs_review.value,
            expected_revisions={item.id: item.revision for item in items},
        )
    finally:
        event.remove(bind, "before_cursor_execute", count_query)

    assert len(updated) == 100
    # The ORM emits a few fixed select-in relationship queries, but no query
    # is issued once per item or project.  Keep this as a CI N+1 guard.
    # JR-M03: the labels selectin relationship adds 2 more fixed queries
    # (work_item_labels + labels batch load); the count stays flat in the
    # item count, which is the invariant this guard protects.
    assert len(queries) <= 14


# --- A09: structured mutation audits -----------------------------------------


def _audit_query():
    from sqlalchemy import select

    from app.models.audit_log import AuditLog

    return select(AuditLog).where(
        AuditLog.action.in_(
            ["work_item.status_change", "work_item.bulk_status_change"]
        )
    )


@pytest.mark.asyncio
async def test_single_transition_records_one_structured_audit(
    db_session, seed_user, seed_project
):
    import json

    item = await _make_item(db_session, seed_user, seed_project)
    before_revision = item.revision

    await change_work_item_status(
        db_session,
        seed_user,
        item.id,
        WorkItemStatus.needs_review.value,
        expected_revision=item.revision,
    )

    entries = (await db_session.execute(_audit_query())).scalars().all()
    assert len(entries) == 1
    payload = json.loads(entries[0].changes)
    assert entries[0].actor_type == seed_user.actor_type
    assert entries[0].entity_id == str(item.id)
    assert payload["from_status"] == WorkItemStatus.needs_triage.value
    assert payload["to_status"] == WorkItemStatus.needs_review.value
    assert payload["before_revision"] == before_revision
    assert payload["after_revision"] == before_revision + 1
    assert payload["entrypoint"] == "http"


@pytest.mark.asyncio
async def test_failed_transition_records_no_audit(db_session, seed_user, seed_project):
    item = await _make_item(db_session, seed_user, seed_project, status="done")

    with pytest.raises(WorkItemStatusRejected):
        await change_work_item_status(
            db_session,
            seed_user,
            item.id,
            WorkItemStatus.in_progress.value,
        )

    entries = (await db_session.execute(_audit_query())).scalars().all()
    assert entries == []


@pytest.mark.asyncio
async def test_batch_transition_records_single_summary_audit(
    db_session, seed_user, seed_project
):
    import json

    items = [
        await _make_item(db_session, seed_user, seed_project),
        await _make_item(db_session, seed_user, seed_project),
    ]
    revisions = {item.id: item.revision for item in items}

    await change_work_items_status(
        db_session,
        seed_user,
        [item.id for item in items],
        WorkItemStatus.needs_review.value,
        expected_revisions=revisions,
    )

    entries = (await db_session.execute(_audit_query())).scalars().all()
    assert len(entries) == 1  # one logical modification, one audit
    payload = json.loads(entries[0].changes)
    assert entries[0].action == "work_item.bulk_status_change"
    assert payload["item_count"] == 2
    assert payload["to_status"] == WorkItemStatus.needs_review.value
    assert sorted(payload["item_ids"]) == sorted(str(item.id) for item in items)


@pytest.mark.asyncio
async def test_rejected_batch_records_no_audit(db_session, seed_user, seed_project):
    valid = await _make_item(db_session, seed_user, seed_project)
    invalid = await _make_item(db_session, seed_user, seed_project, status="done")

    with pytest.raises(BatchStatusTransitionRejected):
        await change_work_items_status(
            db_session,
            seed_user,
            [valid.id, invalid.id],
            WorkItemStatus.in_progress.value,
        )

    entries = (await db_session.execute(_audit_query())).scalars().all()
    assert entries == []
