"""Delivery artifact store tests (P02)."""

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery import artifacts as artifacts_mod
from app.delivery.artifacts import content_tree_digest, read_artifact, store_artifact
from app.models.project import Project
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


async def _world(db: AsyncSession) -> tuple[User, Project, WorkItemPrincipal]:
    owner = User(
        username=f"art-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db.add(owner)
    await db.flush()
    project = Project(
        name=f"ART-{uuid.uuid4().hex[:6]}",
        key=f"A{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db.add(project)
    await db.flush()
    return owner, project, WorkItemPrincipal(owner)


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch):
    root = tmp_path / "artifacts"
    monkeypatch.setattr(artifacts_mod, "STORAGE_ROOT", root)
    return root


@pytest.mark.asyncio
async def test_store_and_read_roundtrip_bytes(db_session):
    owner, project, principal = await _world(db_session)

    artifact = await store_artifact(
        db_session,
        principal,
        project_id=project.id,
        content=b"diff --git a/x.py\n+b\n",
        kind="change_snapshot",
        base_revision="a" * 64,
        head_revision="b" * 64,
    )
    await db_session.commit()

    loaded, content = await read_artifact(db_session, principal, artifact.id)
    assert content == b"diff --git a/x.py\n+b\n"
    assert loaded.sha256 == hashlib_sha(content)
    assert loaded.size_bytes == len(content)
    assert loaded.kind == "change_snapshot"


def hashlib_sha(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()


@pytest.mark.asyncio
async def test_identical_content_reuses_file_keeps_both_sources(db_session):
    owner, project, principal = await _world(db_session)
    content = b"same bytes"

    a1 = await store_artifact(db_session, principal, project_id=project.id,
                              content=content, kind="change_snapshot", run_id=uuid.uuid4())
    a2 = await store_artifact(db_session, principal, project_id=project.id,
                              content=content, kind="log", run_id=uuid.uuid4())
    await db_session.commit()

    assert a1.sha256 == a2.sha256
    assert a1.id != a2.id  # both source links preserved
    assert a1.storage_path == a2.storage_path  # same bytes on disk


@pytest.mark.asyncio
async def test_cross_project_read_refused(db_session, seed_user):
    owner, project, principal = await _world(db_session)
    artifact = await store_artifact(
        db_session, principal, project_id=project.id,
        content=b"secret diff", kind="change_snapshot",
    )
    await db_session.commit()

    outsider = User(
        username=f"out-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex[:8]}@example.test",
    )
    db_session.add(outsider)
    await db_session.flush()

    with pytest.raises(HTTPException) as exc:
        await read_artifact(db_session, WorkItemPrincipal(outsider), artifact.id)
    assert exc.value.status_code in (403, 404)


@pytest.mark.asyncio
async def test_scope_restricted_read_of_foreign_project_artifact(db_session, seed_user):
    owner, project, principal = await _world(db_session)
    artifact = await store_artifact(
        db_session, principal, project_id=project.id,
        content=b"scoped away", kind="log",
    )
    await db_session.commit()

    from app.core.execution_context import ExecutionContext, ExecutionScopes
    from app.core.execution_context import set_execution_context

    scoped = WorkItemPrincipal(
        seed_user, ExecutionScopes(projects=frozenset({"some-other-project"}))
    )
    token = set_execution_context(
        ExecutionContext(user_id=seed_user.id, actor_type="human",
                         entrypoint="mcp", scopes=ExecutionScopes(projects=frozenset({"other"})))
    )
    try:
        with pytest.raises(HTTPException) as exc:
            await read_artifact(db_session, scoped, artifact.id)
    finally:
        from app.core.execution_context import reset_execution_context
        reset_execution_context(token)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_tree_digest_stable_for_same_entries():
    entries = [
        {"path": "a.py", "sha256": "1" * 64},
        {"path": "b.py", "sha256": "2" * 64},
    ]
    d1 = content_tree_digest(entries)
    d2 = content_tree_digest(list(reversed(entries)))
    assert d1 == d2  # order independent (normalized)
    assert d1 == content_tree_digest(entries)
