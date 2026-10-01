"""Bootstrap an isolated backend stack for browser E2E tests (O01).

Starts the real FastAPI application against a throwaway SQLite database with
``ai.stub_responses`` enabled (fixed AI responses, refused in production),
creates the current ORM schema, seeds an isolated admin user + project + work
items, and writes the resulting connection facts to a JSON file for Playwright.
Migration behavior is verified by the separate Alembic migration tests.

Usage:
    uv run --extra dev python scripts/e2e_bootstrap.py --state-dir <dir> --port 8901
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, help="throwaway dir for DB + state file")
    parser.add_argument("--port", type=int, default=8901)
    args = parser.parse_args()

    state_dir = Path(args.state_dir).resolve()
    state_dir.mkdir(parents=True, exist_ok=True)
    db_path = state_dir / "e2e.db"
    # Fresh stack per run: an old database would fail re-seeding.
    if db_path.exists():
        db_path.unlink()
    db_url = f"sqlite+aiosqlite:///{db_path}"

    # 1. Create the current behavioral-test schema. E2E tests exercise
    # application behavior; Alembic history has separate migration gates.
    env = dict(os.environ)
    env["RDTOOLS_DATABASE__URL"] = db_url

    # 2. Create the schema and seed an isolated admin, project, and work items.
    seed_script = f'''
import asyncio

async def seed():
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    import app.models  # noqa: F401
    from app.core.database import Base
    from app.core.security import get_password_hash
    from app.models.project import Project
    from app.models.user import User
    from app.models.work_item import WorkItem
    from app.lean_kanban.service import ensure_default_board
    from app.workflows.statuses import ensure_project_statuses

    engine = create_async_engine({db_url!r})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    async with Session() as db:
        admin = User(
            username="e2e-admin",
            email="e2e-admin@example.test",
            hashed_password=get_password_hash("e2e-password"),
            role="admin",
        )
        db.add(admin)
        await db.flush()
        project = Project(name="E2E Project", key="E2E", owner_id=admin.id)
        db.add(project)
        await db.flush()
        await ensure_project_statuses(db, project.id)
        await ensure_default_board(db, project.id)
        db.add_all([
            WorkItem(title="E2E 主链事项", project_id=project.id, reporter_id=admin.id,
                     status="needs_triage"),
            WorkItem(title="E2E 次要事项", project_id=project.id, reporter_id=admin.id,
                     status="in_progress"),
        ])
        await db.commit()
    await engine.dispose()

asyncio.run(seed())
'''
    subprocess.run([sys.executable, "-c", seed_script], cwd=BACKEND_DIR, env=env, check=True)

    # 3. Launch the real backend with the test-only configuration.
    child_env = dict(env)
    child_env["RDTOOLS_AI__STUB_RESPONSES"] = "true"
    child_env["RDTOOLS_APP__DEBUG"] = "false"
    # 4. Persist the facts for Playwright fixtures/teardown.
    (state_dir / "e2e-state.json").write_text(json.dumps({
        "db_url": db_url,
        "port": args.port,
        "base_url": f"http://127.0.0.1:{args.port}",
        "pid": os.getpid(),
        "admin": {"username": "e2e-admin", "password": "e2e-password"},
    }, indent=2))
    print(f"E2E backend on port {args.port}; state at {state_dir/'e2e-state.json'}", flush=True)
    # Playwright owns this process. Replacing it keeps the webServer alive and
    # lets teardown stop the actual backend instead of leaving an orphan.
    os.chdir(BACKEND_DIR)
    with (state_dir / "backend.log").open("w") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
    os.execvpe(sys.executable, [
        sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(args.port),
    ], child_env)


if __name__ == "__main__":
    main()
