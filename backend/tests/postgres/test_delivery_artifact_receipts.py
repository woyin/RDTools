"""PostgreSQL checks for racing artifact writers sharing an operation key."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.delivery import artifacts as artifacts_mod
from app.delivery.artifacts import store_artifact
from app.models.delivery_artifact import DeliveryArtifact
from app.models.project import Project
from app.models.user import User
from app.work_items.access import WorkItemPrincipal


@pytest.mark.asyncio
@pytest.mark.ai_native_delivery
async def test_concurrent_operation_replay_returns_one_postgres_receipt(
    pg_session, pg_session_factory, monkeypatch, tmp_path,
):
    storage_root = tmp_path / "delivery-artifacts"
    monkeypatch.setattr(artifacts_mod, "STORAGE_ROOT", storage_root)
    user = User(
        username=f"delivery-{uuid.uuid4().hex[:8]}",
        email=f"{uuid.uuid4().hex}@example.test",
    )
    pg_session.add(user)
    await pg_session.flush()
    project = Project(
        name="Concurrent delivery receipt",
        key=f"D{uuid.uuid4().hex[:7].upper()}",
        owner_id=user.id,
    )
    pg_session.add(project)
    await pg_session.commit()

    operation_id = f"parallel-delivery-{uuid.uuid4().hex}"
    content = b"one immutable concurrent snapshot"

    async def submit():
        async with pg_session_factory() as db:
            actor = await db.get(User, user.id)
            assert actor is not None
            artifact = await store_artifact(
                db,
                WorkItemPrincipal(actor),
                project_id=project.id,
                content=content,
                kind="change_snapshot",
                operation_id=operation_id,
            )
            await db.commit()
            return artifact.id

    artifact_ids = await asyncio.gather(submit(), submit())
    assert artifact_ids[0] == artifact_ids[1]

    reader_script = """
import asyncio
import json
import os
import sys
import uuid
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.delivery.artifacts import read_artifact
from app.models.user import User
from app.work_items.access import WorkItemPrincipal

async def main():
    engine = create_async_engine(os.environ["RDTOOLS_PROCESS_TEST_DATABASE_URL"])
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            actor = await db.get(User, uuid.UUID(sys.argv[1]))
            assert actor is not None
            artifact, content = await read_artifact(
                db, WorkItemPrincipal(actor), uuid.UUID(sys.argv[2]),
            )
            print(json.dumps({"sha256": artifact.sha256, "content": content.decode()}))
    finally:
        await engine.dispose()

asyncio.run(main())
"""
    # Pass the database URL as an environment value so credentials never enter
    # the child process command line.
    child_env = os.environ.copy()
    child_env["RDTOOLS_DATABASE__URL"] = child_env["RDTOOLS_TEST_POSTGRES_URL"]
    child_env["RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT"] = str(storage_root)
    child_env["RDTOOLS_PROCESS_TEST_DATABASE_URL"] = child_env["RDTOOLS_DATABASE__URL"]
    restarted_reader = subprocess.run(
        [sys.executable, "-c", reader_script, str(user.id), str(artifact_ids[0])],
        cwd=Path(__file__).resolve().parents[2],
        env=child_env,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert restarted_reader.returncode == 0, restarted_reader.stderr
    assert json.loads(restarted_reader.stdout) == {
        "sha256": hashlib.sha256(content).hexdigest(),
        "content": content.decode(),
    }

    async with pg_session_factory() as reader:
        assert await reader.scalar(
            select(func.count()).select_from(DeliveryArtifact).where(
                DeliveryArtifact.operation_id == operation_id,
            )
        ) == 1
        actor = await reader.get(User, user.id)
        assert actor is not None
        with pytest.raises(HTTPException) as conflict:
            await store_artifact(
                reader,
                WorkItemPrincipal(actor),
                project_id=project.id,
                content=b"different concurrent snapshot",
                kind="change_snapshot",
                operation_id=operation_id,
            )
        assert conflict.value.status_code == 409
