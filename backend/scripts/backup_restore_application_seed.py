"""Private synthetic seed invoked only inside the isolated restore drill."""
from __future__ import annotations

import asyncio
from datetime import date

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.core.config import get_settings
from app.core.security import get_password_hash
from app.lean_kanban.service import ensure_default_board
from app.models.ai_draft import AIDraft
from app.models.attachment import Attachment
from app.models.project import Project
from app.models.time_log import TimeLog
from app.models.user import User
from app.models.work_item import WorkItem, WorkItemLink
from app.workflows.statuses import ensure_project_statuses


async def main() -> None:
    # This helper cannot accidentally seed an arbitrary configured database.
    url = get_settings().database.url
    if url != "postgresql+asyncpg://postgres@127.0.0.1/source":
        raise RuntimeError("Seed is restricted to the isolated source database")
    engine = create_async_engine(url)
    session = async_sessionmaker(engine, expire_on_commit=False)
    async with session() as db:
        user = User(username="restore-admin", email="restore@example.test",
                    hashed_password=get_password_hash("synthetic-restore-password"), role="admin")
        db.add(user)
        await db.flush()
        project = Project(name="Synthetic restore project", key="RST", owner_id=user.id)
        db.add(project)
        await db.flush()
        await ensure_project_statuses(db, project.id)
        await ensure_default_board(db, project.id)
        parent = WorkItem(title="Synthetic restore story", type="story", number=1,
                          project_id=project.id, reporter_id=user.id, owner_id=user.id,
                          status="in_progress", original_estimate=4.0)
        db.add(parent)
        await db.flush()
        child = WorkItem(title="Synthetic restore subtask", type="subtask", number=2,
                         parent_id=parent.id, project_id=project.id, reporter_id=user.id,
                         owner_id=user.id, status="needs_triage")
        db.add(child)
        await db.flush()
        db.add_all([
            WorkItemLink(source_id=child.id, target_id=parent.id, link_type="blocks"),
            TimeLog(work_item_id=parent.id, user_id=user.id, hours=2.5,
                    logged_date=date(2026, 10, 2), description="synthetic restore work"),
            AIDraft(project_id=project.id, created_by=user.id, kind="requirement_refinement",
                    payload={"synthetic": True, "questions": ["Confirm requirements"]},
                    source_ref=str(parent.id), generation_model="synthetic-no-model-call",
                    prompt_version="restore-drill.v1"),
            Attachment(entity_type="work_item", entity_id=parent.id, uploaded_by=user.id,
                       filename="synthetic.txt", content_type="text/plain", file_size=53,
                       storage_path="delivery_artifacts/synthetic.txt"),
        ])
        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
