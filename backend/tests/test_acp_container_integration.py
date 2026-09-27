"""Opt-in end-to-end tests for ACP over an attached container stdio stream."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.code_agent.acp_client import ACPClient
from app.code_agent.service import CodeAgentService
from app.code_agent.executors.container import ContainerExecutor
from app.core.config import ACPAgentConfig, CodeAgentConfig, get_settings
from app.core.database import Base
from app.execution.worker import run_worker_poll_once
from app.models.coding_agent_run import CodingAgentRun
from app.models.execution_job import ExecutionAttempt, ExecutionJob
from app.models.project import Project
from app.models.repository import Repository
from app.models.user import User


@pytest.fixture(scope="module")
def sandbox_image() -> str:
    if os.environ.get("RDTOOLS_RUN_CONTAINER_TESTS") != "1":
        pytest.skip("set RDTOOLS_RUN_CONTAINER_TESTS=1 to build/run the sandbox image")
    if shutil.which("docker") is None:
        pytest.fail("RDTOOLS_RUN_CONTAINER_TESTS=1 but docker is unavailable")
    ready = subprocess.run(["docker", "info"], capture_output=True, timeout=10)
    if ready.returncode != 0:
        pytest.fail("RDTOOLS_RUN_CONTAINER_TESTS=1 but the Docker daemon is unavailable")

    backend = Path(__file__).resolve().parents[1]
    image = f"rdtools-coding-sandbox:test-{uuid.uuid4().hex[:10]}"
    built = subprocess.run(
        ["docker", "build", "--tag", image, "--file", str(backend / "sandbox/Dockerfile"),
         str(backend / "sandbox")],
        capture_output=True, text=True, timeout=300,
    )
    if built.returncode != 0:
        pytest.fail(f"sandbox image build failed: {built.stderr[-2000:]}")
    yield image
    subprocess.run(["docker", "image", "rm", "--force", image],
                   capture_output=True, timeout=30)


@pytest.fixture(scope="module")
def proxy_image() -> str:
    if os.environ.get("RDTOOLS_RUN_CONTAINER_TESTS") != "1":
        pytest.skip("set RDTOOLS_RUN_CONTAINER_TESTS=1 to build/run the sandbox image")
    backend = Path(__file__).resolve().parents[1]
    image = f"rdtools-model-proxy:test-{uuid.uuid4().hex[:10]}"
    built = subprocess.run(
        ["docker", "build", "--tag", image, "--file", str(backend / "sandbox/ModelProxy.Dockerfile"),
         str(backend)],
        capture_output=True, text=True, timeout=300,
    )
    if built.returncode != 0:
        pytest.fail(f"model proxy image build failed: {built.stderr[-2000:]}")
    yield image
    subprocess.run(["docker", "image", "rm", "--force", image],
                   capture_output=True, timeout=30)


@pytest.fixture
def bindable_workspace():
    # Colima shares the user's home directory by default; macOS pytest tmp_path
    # lives under /private/var/folders and is not necessarily mounted in its VM.
    root = Path(__file__).resolve().parents[1] / ".container-test-workspaces" / uuid.uuid4().hex
    root.mkdir(parents=True)
    yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.mark.asyncio
async def test_acp_round_trip_is_confined_to_workspace(
    sandbox_image, monkeypatch, bindable_workspace,
):
    settings = get_settings()
    monkeypatch.setattr(settings.code_agent, "executor_mode", "container")
    monkeypatch.setattr(settings.code_agent.container, "image", sandbox_image)
    workspace = bindable_workspace / "attempt-1"
    workspace.mkdir()
    host_sentinel = bindable_workspace / "host-sentinel.txt"
    host_sentinel.write_text("host-only-private-data")
    (workspace / "container_agent.py").write_text(
        "import json, pathlib, sys\n"
        "sentinel = pathlib.Path(sys.argv[1])\n"
        "def send(value):\n"
        "    print(json.dumps(value), flush=True)\n"
        "for line in sys.stdin:\n"
        "    message = json.loads(line)\n"
        "    method = message.get('method')\n"
        "    params = message.get('params') or {}\n"
        "    if method == 'initialize':\n"
        "        send({'jsonrpc':'2.0','id':message['id'],'result':{'protocolVersion':'1'}})\n"
        "    elif method == 'session/start':\n"
        "        send({'jsonrpc':'2.0','id':message['id'],'result':{'sessionId':'container-session'}})\n"
        "    elif method == 'session/prompt':\n"
        "        try: sentinel.read_text(); sentinel_readable = True\n"
        "        except OSError: sentinel_readable = False\n"
        "        pathlib.Path('isolation.json').write_text(json.dumps({\n"
        "            'sentinel_readable': sentinel_readable,\n"
        "            'docker_socket_exists': pathlib.Path('/var/run/docker.sock').exists(),\n"
        "            'cwd': str(pathlib.Path.cwd()),\n"
        "        }))\n"
        "        pathlib.Path('agent-output.txt').write_text('ACP container completed')\n"
        "        send({'jsonrpc':'2.0','method':'session/event','params':{'kind':'tool','name':'write_file'}})\n"
        "        send({'jsonrpc':'2.0','method':'session/event','params':{'kind':'done','text':'container done'}})\n"
    )
    agent = ACPAgentConfig(
        name="container-mock", transport="stdio", command="python3",
        args=["container_agent.py", str(host_sentinel)], enabled=True,
    )
    run_id = uuid.uuid4()
    client = ACPClient.for_agent(
        agent, run_id=run_id, attempt=1, workspace_path=str(workspace),
    )
    async with client:
        await asyncio.wait_for(client.initialize(), timeout=10)
        session_id = await asyncio.wait_for(client.start_session("/workspace"), timeout=10)

        async def collect_events():
            return [event async for event in client.prompt(session_id, "make a change")]

        events = await asyncio.wait_for(collect_events(), timeout=15)

    assert [event.kind for event in events] == ["tool", "done"]
    assert (workspace / "agent-output.txt").read_text() == "ACP container completed"
    isolation = json.loads((workspace / "isolation.json").read_text())
    assert isolation == {
        "sentinel_readable": False,
        "docker_socket_exists": False,
        "cwd": "/workspace",
    }
    assert client._impl._executor.container_id is None


@pytest.mark.asyncio
async def test_container_reports_exit_code_and_stops_timeout(sandbox_image, bindable_workspace):
    workspace = bindable_workspace / "attempt"
    workspace.mkdir()
    executor = ContainerExecutor(image=sandbox_image, network="none")
    try:
        await executor.start(
            run_id=uuid.uuid4(), attempt=1, workspace_path=str(workspace),
            command="python3", args=["-c", "import time; time.sleep(.2); raise SystemExit(7)"],
            env={},
        )
        assert await asyncio.wait_for(executor.wait(), timeout=20) == 7
    finally:
        await executor.cleanup()

    timeout_executor = ContainerExecutor(image=sandbox_image, network="none")
    try:
        await timeout_executor.start(
            run_id=uuid.uuid4(), attempt=1, workspace_path=str(workspace),
            command="python3", args=["-c", "import time; time.sleep(30)"], env={},
        )
        waiter = asyncio.create_task(timeout_executor.wait())
        await asyncio.sleep(0.2)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(waiter), timeout=0.1)
        await timeout_executor.stop()
        exit_code = await asyncio.wait_for(waiter, timeout=10)
        assert exit_code != 0
    finally:
        await timeout_executor.cleanup()


@pytest.mark.asyncio
async def test_restricted_attempt_reaches_only_controlled_model_proxy(
    sandbox_image, proxy_image, bindable_workspace,
):
    workspace = bindable_workspace / "restricted-attempt"
    workspace.mkdir()
    platform_secret_hash = hashlib.sha256(b"platform-model-secret").hexdigest()
    (workspace / "probe.py").write_text(
        "import hashlib, json, os, socket, urllib.request\n"
        "def blocked(host, port):\n"
        "    try:\n"
        "        socket.create_connection((host, port), timeout=0.8).close()\n"
        "        return False\n"
        "    except OSError:\n"
        "        return True\n"
        "request = urllib.request.Request(\n"
        "    os.environ['OPENAI_BASE_URL'] + '/chat/completions',\n"
        "    data=b'{\"model\":\"probe-model\",\"stream\":true}',\n"
        "    headers={'Authorization':'Bearer ' + os.environ['OPENAI_API_KEY'],\n"
        "             'Content-Type':'application/json'}, method='POST')\n"
        "with urllib.request.urlopen(request, timeout=5) as response:\n"
        "    model_response = response.read().decode()\n"
        "result = {\n"
        "    'model_response_ok': 'data: [DONE]' in model_response and 'ok' in model_response,\n"
        "    'public_ip_blocked': blocked('1.1.1.1', 443),\n"
        "    'host_database_blocked': blocked('host.docker.internal', 55432),\n"
        "    'metadata_blocked': blocked('169.254.169.254', 80),\n"
        f"    'platform_key_in_environment': any(hashlib.sha256(v.encode()).hexdigest() == '{platform_secret_hash}' for v in os.environ.values()),\n"
        "}\n"
        "open('network-probe.json', 'w').write(json.dumps(result))\n"
    )
    executor = ContainerExecutor(
        image=sandbox_image,
        network="restricted",
        allowed_egress_hosts=["api.openai.com"],
        proxy_image=proxy_image,
        model_upstream_base_url="https://api.openai.com/v1",
        model_upstream_api_key="platform-model-secret",
        model_name="probe-model",
        credential_ttl_seconds=60,
        proxy_test_response=True,
    )
    saved_proxy_id = None
    saved_network_name = None
    saved_secret_directory = None
    try:
        await executor.start(
            run_id=uuid.uuid4(), attempt=1, workspace_path=str(workspace),
            command="python3", args=["probe.py"], env={},
        )
        saved_proxy_id = executor.proxy_container_id
        saved_network_name = executor.network_name
        saved_secret_directory = executor._secret_directory
        exit_code = await asyncio.wait_for(executor.wait(), timeout=20)
        if exit_code != 0:
            logs = subprocess.run(
                ["docker", "logs", executor.container_id], capture_output=True,
                text=True, timeout=10,
            )
            proxy_logs = subprocess.run(
                ["docker", "logs", executor.proxy_container_id], capture_output=True,
                text=True, timeout=10,
            )
            pytest.fail(
                f"restricted probe exited {exit_code}; coding={logs.stdout + logs.stderr!r}; "
                f"proxy={proxy_logs.stdout + proxy_logs.stderr!r}"
            )
        probe = json.loads((workspace / "network-probe.json").read_text())
        assert probe == {
            "model_response_ok": True,
            "public_ip_blocked": True,
            "host_database_blocked": True,
            "metadata_blocked": True,
            "platform_key_in_environment": False,
        }
        for container_id in (executor.container_id, executor.proxy_container_id):
            inspected = subprocess.run(
                ["docker", "inspect", container_id], capture_output=True, text=True, timeout=10,
            )
            assert inspected.returncode == 0
            assert "platform-model-secret" not in inspected.stdout
        logs = subprocess.run(
            ["docker", "logs", saved_proxy_id], capture_output=True, text=True, timeout=10,
        )
        assert "platform-model-secret" not in logs.stdout + logs.stderr
        assert all(
            "platform-model-secret" not in path.read_text(errors="ignore")
            for path in workspace.rglob("*") if path.is_file()
        )
    finally:
        await executor.cleanup()
    assert saved_secret_directory is not None and not saved_secret_directory.exists()
    assert saved_network_name is not None
    network = subprocess.run(
        ["docker", "network", "inspect", saved_network_name],
        capture_output=True, timeout=10,
    )
    assert network.returncode != 0


@pytest.mark.asyncio
async def test_durable_worker_runs_acp_agent_in_container(
    sandbox_image, monkeypatch, bindable_workspace,
):
    db_path = bindable_workspace / "durable-code-agent.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    workspace_root = bindable_workspace / "runs"
    source = bindable_workspace / "source"
    source.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.email", "container-test@example.test"],
                   cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Container test"], cwd=source, check=True)
    (source / "README.md").write_text("base\n")
    mock_agent = Path(__file__).resolve().parents[1] / "app/code_agent/_mock_agent.py"
    shutil.copyfile(mock_agent, source / "_mock_agent.py")
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=source, check=True)

    settings = get_settings()
    monkeypatch.setattr(settings, "code_agent", CodeAgentConfig(
        enabled=True,
        executor_mode="container",
        workspace_root=str(workspace_root),
        default_timeout_seconds=60,
        default_agent="mock",
        agents={"mock": ACPAgentConfig(
            name="mock", transport="stdio", command="python3", args=["_mock_agent.py"],
            enabled=True,
        )},
        container={"image": sandbox_image, "network_mode": "none"},
    ))
    monkeypatch.setattr(settings.execution, "job_dispatch", True)
    monkeypatch.setattr(CodeAgentService, "_session_factory", sessions)

    try:
        async with sessions() as db:
            user = User(username=f"container-{uuid.uuid4().hex[:8]}",
                        email=f"container-{uuid.uuid4().hex[:8]}@example.test")
            db.add(user)
            await db.flush()
            project = Project(name="Container task", key=f"CT{uuid.uuid4().hex[:6].upper()}",
                              owner_id=user.id)
            db.add(project)
            await db.flush()
            repository = Repository(
                project_id=project.id, name="source", url="", local_path=str(source),
                default_branch="main",
            )
            db.add(repository)
            await db.commit()
            user_id, repository_id = user.id, repository.id

        async with sessions() as db:
            user = await db.get(User, user_id)
            run = await CodeAgentService(db).start_run(
                user=user, repository_id=repository_id, prompt="edit the source",
            )
            run_id = run.id
            await db.commit()

        assert await run_worker_poll_once(sessions, "container-worker") == 1
        async with sessions() as db:
            run = await db.get(CodingAgentRun, run_id)
            job = await db.scalar(select(ExecutionJob).where(
                ExecutionJob.coding_run_id == run_id,
            ))
            assert run is not None and run.status == "completed", run.error if run else None
            assert job is not None and job.status == "succeeded"
            assert "README.md" in (run.diff or "")
            assert '"new_file.py"' in (run.changed_files or "")
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_durable_cancellation_stops_active_container_before_terminal_state(
    sandbox_image, monkeypatch, bindable_workspace,
):
    db_path = bindable_workspace / "cancel-code-agent.sqlite"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    workspace_root = bindable_workspace / "cancel-runs"
    source = bindable_workspace / "cancel-source"
    source.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=source, check=True)
    subprocess.run(["git", "config", "user.email", "cancel-test@example.test"],
                   cwd=source, check=True)
    subprocess.run(["git", "config", "user.name", "Cancel test"], cwd=source, check=True)
    (source / "blocking_agent.py").write_text(
        "import json, pathlib, sys, time\n"
        "def send(value): print(json.dumps(value), flush=True)\n"
        "for line in sys.stdin:\n"
        "    message = json.loads(line)\n"
        "    method = message.get('method')\n"
        "    if method == 'initialize':\n"
        "        send({'jsonrpc':'2.0','id':message['id'],'result':{'protocolVersion':'1'}})\n"
        "    elif method == 'session/start':\n"
        "        send({'jsonrpc':'2.0','id':message['id'],'result':{'sessionId':'blocking-session'}})\n"
        "    elif method == 'session/prompt':\n"
        "        pathlib.Path('agent-started').write_text('active')\n"
        "        while True: time.sleep(0.1)\n"
    )
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    subprocess.run(["git", "commit", "-qm", "base"], cwd=source, check=True)

    settings = get_settings()
    monkeypatch.setattr(settings, "code_agent", CodeAgentConfig(
        enabled=True,
        executor_mode="container",
        workspace_root=str(workspace_root),
        default_timeout_seconds=60,
        default_agent="blocker",
        agents={"blocker": ACPAgentConfig(
            name="blocker", transport="stdio", command="python3",
            args=["blocking_agent.py"], enabled=True,
        )},
        container={"image": sandbox_image, "network_mode": "none"},
    ))
    monkeypatch.setattr(settings.execution, "job_dispatch", True)
    monkeypatch.setattr(CodeAgentService, "_session_factory", sessions)
    worker = None

    try:
        async with sessions() as db:
            user = User(
                username=f"cancel-{uuid.uuid4().hex[:8]}",
                email=f"cancel-{uuid.uuid4().hex[:8]}@example.test",
            )
            db.add(user)
            await db.flush()
            project = Project(
                name="Cancellation task", key=f"CA{uuid.uuid4().hex[:6].upper()}",
                owner_id=user.id,
            )
            db.add(project)
            await db.flush()
            repository = Repository(
                project_id=project.id, name="cancel-source", url="",
                local_path=str(source), default_branch="main",
            )
            db.add(repository)
            await db.commit()
            user_id, repository_id = user.id, repository.id

        async with sessions() as db:
            user = await db.get(User, user_id)
            run = await CodeAgentService(db).start_run(
                user=user, repository_id=repository_id, prompt="wait until cancelled",
            )
            run_id = run.id
            await db.commit()

        attempt_workspace = Path(run.workspace_path).parent / f"{run.id}-attempt-1"
        worker = asyncio.create_task(run_worker_poll_once(sessions, "cancel-worker"))
        deadline = asyncio.get_running_loop().time() + 10
        while not (attempt_workspace / "agent-started").exists():
            if worker.done():
                pytest.fail(f"worker exited before starting ACP ({worker.exception()!r})")
            if asyncio.get_running_loop().time() >= deadline:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
                pytest.fail("container ACP agent did not start before cancellation probe")
            await asyncio.sleep(0.05)

        async with sessions() as db:
            user = await db.get(User, user_id)
            cancel_result = await CodeAgentService(db).cancel_run(run_id, user)
            await db.commit()
        assert cancel_result.status == "running"
        assert cancel_result.cancel_requested is True
        assert await asyncio.wait_for(worker, timeout=15) == 1

        async with sessions() as db:
            run = await db.get(CodingAgentRun, run_id)
            job = await db.scalar(select(ExecutionJob).where(
                ExecutionJob.coding_run_id == run_id,
            ))
            attempt = await db.scalar(select(ExecutionAttempt).where(
                ExecutionAttempt.job_id == job.id,
            ))
            assert run.status == "cancelled"
            assert job.status == "cancelled" and job.cancel_requested
            assert job.finished_cancel is not None
            assert attempt.status == "cancelled" and attempt.finished_at is not None

        remaining = subprocess.run(
            ["docker", "ps", "-a", "-q", "--filter", f"label=rdtools.run_id={run_id}"],
            capture_output=True, text=True, timeout=10,
        )
        assert remaining.returncode == 0 and not remaining.stdout.strip()
    finally:
        if worker is not None and not worker.done():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        await engine.dispose()
