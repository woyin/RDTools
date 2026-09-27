"""Delivery artifact store tests (P02)."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.delivery import artifacts as artifacts_mod
from app.delivery.artifacts import content_tree_digest, read_artifact, store_artifact
from app.models.project import Project
from app.models.coding_agent_run import CodingAgentRun
from app.models.repository import Repository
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
@pytest.mark.ai_native_delivery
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

    from sqlalchemy.ext.asyncio import async_sessionmaker

    sessions = async_sessionmaker(db_session.bind, expire_on_commit=False)
    async with sessions() as restarted_reader:
        reloaded, persisted_content = await read_artifact(
            restarted_reader, principal, artifact.id,
        )
    assert persisted_content == content
    assert reloaded.sha256 == hashlib_sha(persisted_content)


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_operation_id_replays_same_receipt_and_rejects_changed_bytes(db_session):
    from sqlalchemy import select, func

    owner, project, principal = await _world(db_session)
    kwargs = {
        "project_id": project.id,
        "content": b"stable artifact bytes",
        "kind": "change_snapshot",
        "operation_id": "mcp-delivery-001",
    }
    first = await store_artifact(db_session, principal, **kwargs)
    replay = await store_artifact(db_session, principal, **kwargs)
    await db_session.commit()

    assert replay.id == first.id
    assert replay.request_hash == first.request_hash
    assert await db_session.scalar(select(func.count()).select_from(type(first))) == 1

    with pytest.raises(HTTPException) as conflict:
        await store_artifact(
            db_session, principal, **{**kwargs, "content": b"changed bytes"},
        )
    assert conflict.value.status_code == 409


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_run_artifact_rejects_cross_project_and_changed_frozen_inputs(db_session):
    owner, project, principal = await _world(db_session)
    repository = Repository(
        project_id=project.id,
        name="lineage-repo",
        url="https://example.test/repo.git",
    )
    db_session.add(repository)
    await db_session.flush()
    run = CodingAgentRun(
        project_id=project.id,
        repository_id=repository.id,
        user_id=owner.id,
        input_version="a" * 64,
        agent_name="test-agent",
        prompt="capture a stable snapshot",
        workspace_path="/tmp/delivery-artifacts-test",
        status="completed",
    )
    db_session.add(run)
    await db_session.flush()
    other_project = Project(
        name="Other",
        key=f"O{uuid.uuid4().hex[:6].upper()}",
        owner_id=owner.id,
    )
    db_session.add(other_project)
    await db_session.flush()

    with pytest.raises(HTTPException) as changed_input:
        await store_artifact(
            db_session,
            principal,
            project_id=project.id,
            repository_id=repository.id,
            run_id=run.id,
            input_version="b" * 64,
            content=b"snapshot",
            kind="change_snapshot",
        )
    assert changed_input.value.status_code == 409

    with pytest.raises(HTTPException) as cross_project:
        await store_artifact(
            db_session,
            principal,
            project_id=other_project.id,
            run_id=run.id,
            content=b"snapshot",
            kind="change_snapshot",
        )
    assert cross_project.value.status_code == 409

    other_repository = Repository(
        project_id=project.id,
        name="other-lineage-repo",
        url="https://example.test/other.git",
    )
    db_session.add(other_repository)
    await db_session.flush()
    with pytest.raises(HTTPException) as cross_repository:
        await store_artifact(
            db_session,
            principal,
            project_id=project.id,
            repository_id=other_repository.id,
            run_id=run.id,
            content=b"snapshot",
            kind="change_snapshot",
        )
    assert cross_repository.value.status_code == 409


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_read_rejects_artifact_bytes_that_do_not_match_saved_digest(db_session):
    owner, project, principal = await _world(db_session)
    artifact = await store_artifact(
        db_session,
        principal,
        project_id=project.id,
        content=b"original bytes",
        kind="change_snapshot",
    )
    await db_session.commit()
    Path(artifact.storage_path).write_bytes(b"tampered bytes")

    with pytest.raises(HTTPException) as mismatch:
        await read_artifact(db_session, principal, artifact.id)
    assert mismatch.value.status_code == 409


@pytest.mark.ai_native_delivery
def test_concurrent_content_publish_uses_unique_temporary_files(isolated_storage):
    import hashlib
    import threading

    content = b"identical concurrent evidence" * 1024
    digest = hashlib.sha256(content).hexdigest()
    path = artifacts_mod._storage_path(isolated_storage, digest)
    barrier = threading.Barrier(8)

    def publish():
        barrier.wait(timeout=5)
        artifacts_mod._publish_content(path, content, digest)

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = [executor.submit(publish) for _ in range(8)]
        for future in futures:
            future.result(timeout=10)

    assert path.read_bytes() == content
    assert not list(isolated_storage.rglob("*.tmp"))


def hashlib_sha(content: bytes) -> str:
    import hashlib

    return hashlib.sha256(content).hexdigest()


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_identical_content_reuses_file_keeps_both_sources(db_session):
    owner, project, principal = await _world(db_session)
    content = b"same bytes"

    a1 = await store_artifact(db_session, principal, project_id=project.id,
                              content=content, kind="change_snapshot")
    a2 = await store_artifact(db_session, principal, project_id=project.id,
                              content=content, kind="log")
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
