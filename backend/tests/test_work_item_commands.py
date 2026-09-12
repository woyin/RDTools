"""Tests for the governed work item creation use case (A06)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.team import ProjectMember
from app.models.user import User, UserKind
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal
from app.work_items.commands import create_work_item, update_work_item
from app.work_items.schemas import WorkItemCreate, WorkItemUpdate


async def _project_with_owner(db: AsyncSession) -> tuple[Project, User]:
    owner = User(
        username=f"u-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"Proj-{uuid.uuid4().hex[:6]}",
        key=f"P{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return project, owner


def _principal(user: User) -> WorkItemPrincipal:
    return WorkItemPrincipal(user)


async def _count(db: AsyncSession, title_prefix: str) -> int:
    rows = (
        await db.execute(select(WorkItem).where(WorkItem.title.like(f"{title_prefix}%")))
    ).scalars().all()
    return len(rows)


@pytest.mark.asyncio
async def test_create_sets_reporter_and_audits_in_same_transaction(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    data = WorkItemCreate(title="Governed creation", project_id=project.id)
    item = await create_work_item(db_session, _principal(seed_user), data)
    await db_session.commit()

    assert item.reporter_id == seed_user.id
    assert item.revision == 1
    audits = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.create",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalars().all()
    assert len(audits) == 1
    assert audits[0].actor_type == seed_user.actor_type


@pytest.mark.asyncio
async def test_create_rejects_agent_owner(db_session, seed_user):
    agent = User(
        username=f"agent-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
        user_kind=UserKind.agent.value,
    )
    db_session.add(agent)
    await db_session.flush()

    data = WorkItemCreate(title="Agent owner", owner_id=agent.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 400
    assert await _count(db_session, "Agent owner") == 0


@pytest.mark.asyncio
async def test_create_rejects_project_without_permission(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)

    data = WorkItemCreate(title="Forbidden project", project_id=project.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 403
    assert await _count(db_session, "Forbidden project") == 0


@pytest.mark.asyncio
async def test_create_rejects_cross_project_parent(db_session, seed_user):
    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    other_project, _ = await _project_with_owner(db_session)
    parent = WorkItem(title="Other parent", project_id=other_project.id)
    db_session.add(parent)
    await db_session.flush()

    data = WorkItemCreate(title="Bad parent", project_id=project.id, parent_id=parent.id)
    with pytest.raises(HTTPException) as exc:
        await create_work_item(db_session, _principal(seed_user), data)
    assert exc.value.status_code == 422
    assert await _count(db_session, "Bad parent") == 0


@pytest.mark.asyncio
async def test_audit_failure_leaves_no_work_item(db_session, seed_user, monkeypatch):
    from app.audit_logs.service import AuditService

    project, _ = await _project_with_owner(db_session)
    db_session.add(ProjectMember(project_id=project.id, user_id=seed_user.id))
    await db_session.flush()

    async def boom(*args, **kwargs):
        raise RuntimeError("audit storage failure")

    monkeypatch.setattr(AuditService, "log_action", boom)

    data = WorkItemCreate(title="Doomed creation", project_id=project.id)
    with pytest.raises(RuntimeError, match="audit storage failure"):
        await create_work_item(db_session, _principal(seed_user), data)
    await db_session.rollback()

    assert await _count(db_session, "Doomed creation") == 0
    audits = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.action == "work_item.create")
        )
    ).scalars().all()
    assert audits == []


# --- A07: revision-constrained updates ---------------------------------------


async def _owned_item(db: AsyncSession, seed_user) -> WorkItem:
    project, _ = await _project_with_owner(db)
    from app.models.team import ProjectMember as PM

    db.add(PM(project_id=project.id, user_id=seed_user.id))
    await db.flush()
    data = WorkItemCreate(
        title="Revision target", description="original", project_id=project.id
    )
    item = await create_work_item(db, _principal(seed_user), data)
    await db.commit()
    return item


@pytest.mark.asyncio
async def test_description_update_bumps_revision(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description="rewritten"),
    )
    await db_session.commit()
    assert updated.revision == original_revision + 1
    assert updated.description == "rewritten"


@pytest.mark.asyncio
async def test_owner_update_bumps_revision(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    member = User(
        username=f"m-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(member)
    await db_session.flush()
    from app.models.team import ProjectMember as PM

    db_session.add(PM(project_id=item.project_id, user_id=member.id))
    await db_session.flush()

    updated = await update_work_item(
        db_session, _principal(seed_user), item.id, WorkItemUpdate(owner_id=member.id)
    )
    await db_session.commit()
    assert updated.revision == original_revision + 1
    assert updated.owner_id == member.id


@pytest.mark.asyncio
async def test_stale_expected_revision_rejected_without_partial_write(
    db_session, seed_user
):
    item = await _owned_item(db_session, seed_user)
    item_id = item.id
    # First move the item forward so a genuinely stale revision can be sent.
    await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description="bump once"),
    )
    await db_session.commit()
    current_revision = item.revision
    stale = current_revision - 1

    from app.work_items.status import WorkItemStatusConflict

    with pytest.raises(WorkItemStatusConflict):
        await update_work_item(
            db_session,
            _principal(seed_user),
            item.id,
            WorkItemUpdate(description="must not land", expected_revision=stale),
        )
    await db_session.rollback()

    refreshed = await db_session.get(WorkItem, item_id)
    await db_session.refresh(refreshed)  # rollback expired identity-map objects
    assert refreshed.description == "bump once"
    assert refreshed.revision == current_revision


@pytest.mark.asyncio
async def test_explicit_null_clears_field_and_bumps_revision(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description=None),
    )
    await db_session.commit()
    assert updated.description is None
    assert updated.revision == original_revision + 1


@pytest.mark.asyncio
async def test_no_substance_change_keeps_revision(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description="original"),
    )
    await db_session.commit()
    assert updated.revision == item.revision


@pytest.mark.asyncio
async def test_mixed_status_and_fields_bump_revision_once(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    from app.models.work_item import WorkItemStatus

    original_revision = item.revision
    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(
            status=WorkItemStatus.needs_review,
            description="updated along the transition",
        ),
    )
    await db_session.commit()
    assert updated.status == WorkItemStatus.needs_review.value
    assert updated.description == "updated along the transition"
    assert updated.revision == original_revision + 1


@pytest.mark.asyncio
async def test_legacy_update_without_version_still_bumps(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(title="Renamed without version"),
    )
    await db_session.commit()
    assert updated.title == "Renamed without version"
    assert updated.revision == original_revision + 1


@pytest.mark.asyncio
async def test_project_migration_requires_target_permission(db_session, seed_user):
    item = await _owned_item(db_session, seed_user)
    other_project, _ = await _project_with_owner(db_session)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        await update_work_item(
            db_session,
            _principal(seed_user),
            item.id,
            WorkItemUpdate(project_id=other_project.id),
        )
    assert exc.value.status_code == 403


# --- A09: one structured audit per logical modification ----------------------


@pytest.mark.asyncio
async def test_mixed_update_records_exactly_one_audit(db_session, seed_user):
    import json

    from app.audit_logs.service import AuditService  # noqa: F401
    from app.models.audit_log import AuditLog
    from app.models.work_item import WorkItemStatus

    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(
            status=WorkItemStatus.needs_review,
            description="combined change",
        ),
    )
    await db_session.commit()

    entries = (
        await db_session.execute(
            select(AuditLog).where(AuditLog.entity_id == str(item.id))
        )
    ).scalars().all()
    # One creation audit (from the use case) plus ONE update audit — the
    # wrapped status transition must not add its own.
    actions = sorted(entry.action for entry in entries)
    assert actions == ["work_item.create", "work_item.status_change"]
    update_entry = entries[-1]
    payload = json.loads(update_entry.changes)
    assert payload["from_status"] == WorkItemStatus.needs_triage.value
    assert payload["to_status"] == WorkItemStatus.needs_review.value
    assert payload["before_revision"] == original_revision
    assert payload["after_revision"] == original_revision + 1
    assert "description" in payload["changed_fields"]


@pytest.mark.asyncio
async def test_field_update_records_update_audit(db_session, seed_user):
    import json

    from app.models.audit_log import AuditLog

    item = await _owned_item(db_session, seed_user)
    await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description="just fields"),
    )
    await db_session.commit()

    entry = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.update",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalar_one()
    payload = json.loads(entry.changes)
    assert payload["changed_fields"] == ["description"]
    assert payload["entrypoint"] == "http"


@pytest.mark.asyncio
async def test_noop_update_records_no_audit(db_session, seed_user):
    from app.models.audit_log import AuditLog

    item = await _owned_item(db_session, seed_user)
    await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(description="original"),
    )
    await db_session.commit()

    entries = (
        await db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "work_item.update",
                AuditLog.entity_id == str(item.id),
            )
        )
    ).scalars().all()
    assert entries == []


# --- R05: executable task brief ------------------------------------------------


async def _repo(db: AsyncSession, seed_user, seed_project):
    from app.models.repository import Repository

    repo = Repository(
        project_id=seed_project.id,
        name=f"repo-{uuid.uuid4().hex[:6]}",
        url="https://example.com/r.git",
    )
    db.add(repo)
    await db.flush()
    return repo


@pytest.mark.asyncio
async def test_brief_fields_roundtrip_with_stable_acceptance_ids(
    db_session, seed_user, seed_project
):
    repo = await _repo(db_session, seed_user, seed_project)
    item = await _owned_item(db_session, seed_user)
    original_revision = item.revision
    # The repository must live in the item's own project.
    from app.models.repository import Repository as RepoModel

    repo.project_id = item.project_id
    await db_session.flush()

    updated = await update_work_item(
        db_session,
        _principal(seed_user),
        item.id,
        WorkItemUpdate(
            execution_constraints="只改登录模块",
            target_repository_id=repo.id,
            acceptance_items=[
                {"id": "acc-1", "text": "登录成功跳转首页"},
                {"text": "错误提示清晰"},
            ],
        ),
    )
    await db_session.commit()

    assert updated.execution_constraints == "只改登录模块"
    assert updated.target_repository_id == repo.id
    entries = updated.acceptance_items
    assert entries[0]["id"] == "acc-1"  # caller-supplied stable id kept
    assert entries[1]["id"]  # missing id assigned server-side
    assert updated.revision == original_revision + 1


@pytest.mark.asyncio
async def test_cross_project_target_repository_rejected(db_session, seed_user):
    from fastapi import HTTPException

    item = await _owned_item(db_session, seed_user)
    other_project, _ = await _project_with_owner(db_session)
    from app.models.repository import Repository

    foreign_repo = Repository(
        project_id=other_project.id,
        name="foreign-repo",
        url="https://example.com/f.git",
    )
    db_session.add(foreign_repo)
    await db_session.flush()

    with pytest.raises(HTTPException) as exc:
        await update_work_item(
            db_session,
            _principal(seed_user),
            item.id,
            WorkItemUpdate(target_repository_id=foreign_repo.id),
        )
    assert exc.value.status_code == 422
    assert "不属于该项目" in exc.value.detail


@pytest.mark.asyncio
async def test_missing_execution_requirements_helper(db_session, seed_user, seed_project):
    """早期想法可无验收保存；启动前用 helper 列出缺项（R20 执行入口使用）。"""
    from app.work_items.commands import missing_execution_requirements

    item = await _owned_item(db_session, seed_user)
    item.owner_id = seed_user.id
    await db_session.flush()
    missing = missing_execution_requirements(item)
    assert set(missing) == {"target_repository", "acceptance_items"}
