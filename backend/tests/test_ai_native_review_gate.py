"""Public API coverage for the independent review gate (AN-D02)."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import uuid
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.ai.agents.service as agent_service_module
import app.code_agent.service as code_agent_module
import app.core.database as database_module
from app.ai.providers.base import AIProvider
from app.core.config import ACPAgentConfig, CodeAgentConfig, get_settings
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User


def _tool_action(name: str, arguments: dict) -> str:
    return json.dumps({
        "thought": "perform the requested delivery step",
        "action": {"tool": name, "arguments": arguments},
        "final": False,
    })


class _ReviewGateProvider(AIProvider):
    """Deterministic provider responses at the external model boundary."""

    def __init__(self, project_id: uuid.UUID):
        self.actions = [
            _tool_action("drive_coding_agent", {
                "project_id": str(project_id),
                "prompt": "create a synthetic credential fixture for review testing",
                "agent_name": "mock-secret",
            }),
            _tool_action("open_pr", {
                "project_id": str(project_id),
                "title": "test: review synthetic credential",
            }),
        ]

    async def chat_completion(self, messages, **kwargs) -> str:
        if "独立审查者" in messages[0]["content"]:
            return json.dumps({"findings": []})
        return self.actions.pop(0)

    async def stream_completion(self, messages, **kwargs) -> AsyncGenerator[str, None]:
        yield ""


def _create_local_repo(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "review-test@example.test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Review Test"], cwd=path, check=True)
    (path / "README.md").write_text("review gate fixture\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "initial fixture"], cwd=path, check=True)


async def _drain_background_tasks(timeout: float = 15.0) -> None:
    current = asyncio.current_task()
    pending = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
    if pending:
        await asyncio.wait_for(asyncio.gather(*pending), timeout=timeout)


@pytest_asyncio.fixture
async def review_gate_sessions(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'review-gate.sqlite'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.ai_native_review
async def test_open_pr_approval_exposes_blocking_static_secret_finding(
    app_client, monkeypatch, tmp_path, review_gate_sessions,
):
    sessions = review_gate_sessions

    source_repo = tmp_path / "source-repository"
    _create_local_repo(source_repo)
    async with sessions() as db:
        user = User(username="review-gate-user", email="review-gate@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="Review Gate", key="RVWGATE", owner_id=user.id)
        db.add(project)
        await db.flush()
        repository = Repository(
            project_id=project.id,
            name="review-gate-fixture",
            url="",
            local_path=str(source_repo),
            default_branch="main",
        )
        db.add(repository)
        await db.commit()
        user_id = user.id
        project_id = project.id
        repository_id = repository.id

    async def override_db():
        async with sessions() as db:
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    async def override_user():
        async with sessions() as db:
            return await db.get(User, user_id)

    app_client.dependency_overrides[get_db] = override_db
    app_client.dependency_overrides[get_current_user] = override_user

    settings = get_settings()
    monkeypatch.setattr(settings.execution, "job_dispatch", False)
    monkeypatch.setattr(settings, "code_agent", CodeAgentConfig(
        enabled=True,
        default_agent="mock-secret",
        default_timeout_seconds=60,
        workspace_root=str(tmp_path / "workspaces"),
        agents={
            "mock-secret": ACPAgentConfig(
                name="mock-secret",
                command=sys.executable,
                args=["-m", "app.code_agent._mock_agent"],
                env={"RDTOOLS_MOCK_MODE": "secret"},
                enabled=True,
            ),
        },
    ))
    provider = _ReviewGateProvider(project_id)
    monkeypatch.setattr(agent_service_module, "_get_provider", lambda: provider)
    monkeypatch.setattr(database_module, "async_session", sessions)
    monkeypatch.setattr(
        code_agent_module.CodeAgentService, "_session_factory", sessions,
    )

    transport = ASGITransport(app=app_client)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        started = await client.post("/api/v1/ai/agents/run", json={
            "goal": "review the code agent change before requesting a PR",
            "project_id": str(project_id),
            "repository_id": str(repository_id),
            "max_steps": 4,
        })
        assert started.status_code == 201, started.text
        await _drain_background_tasks()

        run = await client.get(f"/api/v1/ai/agents/runs/{started.json()['id']}")
        assert run.status_code == 200, run.text
        assert run.json()["status"] == "awaiting_approval"
        approval_id = run.json()["approval_request_id"]
        approval = await client.get(f"/api/v1/approvals/{approval_id}")
        missing_reason = await client.post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={"status": "approved", "decision_notes": "通过"},
        )
        still_pending = await client.get(f"/api/v1/approvals/{approval_id}")
        approved = await client.post(
            f"/api/v1/approvals/{approval_id}/decision",
            json={
                "status": "approved",
                "decision_notes": "经安全评审后决定",
                "risk_override_reason": "测试用合成凭据已计划在合并前移除",
            },
        )
        paused_run = await client.get(f"/api/v1/ai/agents/runs/{started.json()['id']}")

    assert approval.status_code == 200, approval.text
    payload = approval.json()["payload"]
    assert payload.get("review_status") == "completed", payload
    assert payload["coverage_status"] == "complete"
    assert payload["snapshot_id"]
    assert "secrets.py" in payload["covered_files"]
    assert payload["omitted_files"] == []
    assert payload["blocking"] is True
    assert payload["auto_approvable"] is False
    assert any(
        finding["severity"] == "error"
        and finding["source"] == "static"
        and "硬编码" in finding["description"]
        for finding in payload["findings"]
    )
    assert missing_reason.status_code == 409
    assert still_pending.json()["status"] == "pending"
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert "风险例外原因：测试用合成凭据" in approved.json()["decision_notes"]
    # The human decision schedules a resume; the approval itself never opens
    # the PR or skips the worker authorization/review boundary.
    assert paused_run.json()["status"] == "awaiting_approval"
