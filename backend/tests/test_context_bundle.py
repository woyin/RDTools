"""Task-context bundle assembly tests (R07)."""

import hashlib
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.context_bundle import build_task_context_bundle, save_context_bundle
from app.models.agent_run import ContextBundle
from app.models.project import Project
from app.models.user import User
from app.models.wiki import WikiPage, WikiSpace
from app.models.work_item import WorkItem
from app.work_items.access import WorkItemPrincipal


async def _world(db_session: AsyncSession, *, with_wiki: bool = False):
    owner = User(
        username=f"ctx-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(owner)
    await db_session.flush()
    project = Project(
        name=f"CTX-{uuid.uuid4().hex[:6]}",
        key=f"C{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(project)
    await db_session.flush()
    space = WikiSpace(project_id=project.id, name="docs")
    db_session.add(space)
    await db_session.flush()
    page = WikiPage(
        space_id=space.id,
        title="登录功能设计",
        content="设计方案正文",
        author_id=owner.id,
    )
    if with_wiki:
        db_session.add(page)
        await db_session.flush()
    item = WorkItem(
        title="ctx item",
        project_id=project.id,
        reporter_id=owner.id,
        owner_id=owner.id,
        description="实现登录",
        execution_constraints="只改登录模块",
        acceptance_items=[{"id": "a1", "text": "登录成功"}],
    )
    db_session.add(item)
    await db_session.flush()
    return owner, project, item, page


@pytest.mark.asyncio
async def test_bundle_includes_project_material(db_session):
    owner, project, item, page = await _world(db_session, with_wiki=True)
    principal = WorkItemPrincipal(owner)

    bundle = await build_task_context_bundle(db_session, principal, item)

    kinds = [entry["kind"] for entry in bundle["entries"]]
    assert "item_brief" in kinds
    assert "wiki_page" in kinds
    brief = next(e for e in bundle["entries"] if e["kind"] == "item_brief")
    expected = hashlib.sha256(
        "实现登录\n只改登录模块\n1. 登录成功".encode()
    ).hexdigest()
    assert brief["sha256"] == expected
    assert bundle["missing"] == ["target_repository"]


@pytest.mark.asyncio
async def test_identical_inputs_produce_identical_hash(db_session):
    owner, project, item, _ = await _world(db_session)
    principal = WorkItemPrincipal(owner)

    b1 = await build_task_context_bundle(db_session, principal, item)
    b2 = await build_task_context_bundle(db_session, principal, item)
    assert b1["input_hash"] == b2["input_hash"]

    # A source change is detectable: the hash moves.
    item.description = "实现登录（改）"
    await db_session.flush()
    b3 = await build_task_context_bundle(db_session, principal, item)
    assert b3["input_hash"] != b1["input_hash"]


@pytest.mark.asyncio
async def test_hidden_project_material_never_enters_bundle(db_session, seed_user):
    """非成员在检索前即被拒绝：隐藏资料不进包。"""
    stranger = User(
        username=f"hid-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(stranger)
    await db_session.flush()
    project = Project(
        name=f"H-{uuid.uuid4().hex[:6]}",
        key=f"H{uuid.uuid4().hex[:6].upper()}",
        owner_id=stranger.id,
    )
    db_session.add(project)
    await db_session.flush()
    space = WikiSpace(project_id=project.id, name="secret docs")
    db_session.add(space)
    await db_session.flush()
    db_session.add(WikiPage(
        space_id=space.id,
        title="机密设计",
        content="绝密内容",
        author_id=stranger.id,
    ))
    await db_session.flush()

    with pytest.raises(HTTPException) as exc:
        await build_task_context_bundle(
            db_session,
            WorkItemPrincipal(seed_user),
            WorkItem(
                title="probe", project_id=project.id, reporter_id=stranger.id
            ),
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_budget_truncation_is_recorded(db_session):
    owner, project, item, _ = await _world(db_session)
    item.description = "长" * 5000
    await db_session.flush()

    bundle = await build_task_context_bundle(
        db_session, WorkItemPrincipal(owner), item, budget_chars=1000
    )
    assert bundle["omitted_chars"] > 0
    brief = next(e for e in bundle["entries"] if e["kind"] == "item_brief")
    assert brief["truncated"] is True
    assert len(brief["text"]) <= 1000


@pytest.mark.asyncio
async def test_snapshots_are_append_only_history(db_session):
    owner, project, item, _ = await _world(db_session)
    principal = WorkItemPrincipal(owner)

    b1 = await build_task_context_bundle(db_session, principal, item)
    id1 = await save_context_bundle(db_session, principal, item, b1)

    item.description = "changed source"
    await db_session.flush()
    b2 = await build_task_context_bundle(db_session, principal, item)
    id2 = await save_context_bundle(db_session, principal, item, b2)
    await db_session.commit()

    assert id1 != id2
    assert b1["input_hash"] != b2["input_hash"]
    # History retained: the first snapshot is unchanged.
    first = await db_session.get(ContextBundle, id1)
    await db_session.refresh(first)
    assert first.input_hash == b1["input_hash"]


@pytest.mark.asyncio
async def test_bundle_never_contains_credentials(db_session):
    owner, project, item, _ = await _world(db_session)
    bundle = await build_task_context_bundle(db_session, WorkItemPrincipal(owner), item)
    blob = str(bundle)
    for secret_marker in ("hashed_password", "api_key", "secret_key", "password"):
        assert secret_marker not in blob
