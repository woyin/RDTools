"""SIGTERM is delivered to the actual worker process, with a local model HTTP server."""

import asyncio
import json
import os
from pathlib import Path
import signal
import sys

import pytest
from sqlalchemy import select

from app.ai.agents.service import AgentService
from app.core.config import get_settings
from app.models.agent_run import AgentRun
from app.models.execution_job import ExecutionJob
from app.models.project import Project
from app.models.user import User


@pytest.mark.asyncio
@pytest.mark.parametrize("finish_in_time", [True, False])
async def test_sigterm_stops_claiming_and_bounds_inflight_drain(pg_session_factory, monkeypatch, finish_in_time):
    monkeypatch.setattr(get_settings().execution, "job_dispatch", True)
    async with pg_session_factory() as db:
        user = User(username="shutdown", email="shutdown@example.test")
        db.add(user)
        await db.flush()
        project = Project(name="shutdown", key="SHUT", owner_id=user.id)
        db.add(project)
        await db.flush()
        for index in range(2):
            await AgentService(db).start_run_background(user=user, project_id=project.id,
                                                       goal=f"shutdown probe {index}")

    entered, release = asyncio.Event(), asyncio.Event()
    calls = []
    handlers = set()

    async def model_connection(reader, writer):
        current = asyncio.current_task()
        handlers.add(current)
        try:
            header = await reader.readuntil(b"\r\n\r\n")
            length = next(int(line.split(b":", 1)[1]) for line in header.split(b"\r\n")
                          if line.lower().startswith(b"content-length:"))
            request = json.loads(await reader.readexactly(length))
            calls.append(request)
            entered.set()
            await release.wait()
            body = json.dumps({"id": "local-test", "object": "chat.completion", "created": 0,
                               "model": "local-test", "choices": [{"index": 0, "finish_reason": "stop",
                               "message": {"role": "assistant", "content": json.dumps({"final": True, "answer": "ok"})}}]}).encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
                         + str(len(body)).encode() + b"\r\n\r\n" + body)
            await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()
            handlers.discard(current)

    server = await asyncio.start_server(model_connection, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    env = {**os.environ,
           "RDTOOLS_DATABASE__URL": os.environ["RDTOOLS_TEST_POSTGRES_URL"],
           "RDTOOLS_AI__DEFAULT_PROVIDER": "openai", "RDTOOLS_AI__STUB_RESPONSES": "false",
           "RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE": f"http://127.0.0.1:{port}/v1",
           "RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY": "test-only",
           "RDTOOLS_AI__PROVIDERS__OPENAI__MODEL": "local-test"}
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.execution.worker", "--drain-timeout", "3" if finish_in_time else "0.2",
        cwd=Path(__file__).parents[2], env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        await asyncio.wait_for(entered.wait(), 10)
        process.send_signal(signal.SIGTERM)
        if finish_in_time:
            release.set()
        stdout, stderr = await asyncio.wait_for(process.communicate(), 6)
        assert process.returncode == 0, (stdout + stderr).decode()[-2000:]
        assert len(calls) == 1
        async with pg_session_factory() as db:
            jobs = list(await db.scalars(select(ExecutionJob)))
            assert sorted(job.status for job in jobs) == ["pending", "succeeded" if finish_in_time else "running"]
            terminal_runs = list(await db.scalars(select(AgentRun).where(AgentRun.finished_at.is_not(None))))
            assert len(terminal_runs) == (1 if finish_in_time else 0)
    finally:
        release.set()
        if process.returncode is None:
            process.kill()
            await process.communicate()
        server.close()
        await server.wait_closed()
        await asyncio.gather(*handlers, return_exceptions=True)
