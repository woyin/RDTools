"""Container-isolated execution adapter for coding agent attempts (R22).

Uses container specifications:
- Labels container with run_id and attempt number for exact tracking.
- Mounts only the dedicated workspace path; never mounts host /, home, or docker.sock.
- Runs with read-only rootfs and separate /tmp tmpfs mount.
- Enforces non-root user (UID 1000).
- Cleans up containers upon attempt completion.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from app.code_agent.executors.base import BaseExecutor

logger = logging.getLogger("app.code_agent.executors.container")


class ContainerExecutor(BaseExecutor):
    """Executes coding attempts inside isolated OCI containers."""

    def __init__(
        self,
        *,
        image: str = "rdtools-coding-sandbox:latest",
        read_only_rootfs: bool = True,
        user: str = "1000:1000",
        cpus: float = 2.0,
        memory: str = "4g",
        pids_limit: int = 200,
        network: str = "none",
    ) -> None:
        self.image = image
        self.read_only_rootfs = read_only_rootfs
        self.user = user
        self.cpus = cpus
        self.memory = memory
        self.pids_limit = pids_limit
        self.network = network

        self.container_id: str | None = None
        self.run_id: uuid.UUID | None = None
        self.attempt: int = 1
        self._proc: asyncio.subprocess.Process | None = None

    def container_name(self) -> str:
        assert self.run_id is not None
        return f"rdtools-run-{self.run_id}-att-{self.attempt}"

    def build_docker_run_args(
        self,
        *,
        workspace_path: str,
        command: str,
        args: list[str],
        env: dict[str, str],
    ) -> list[str]:
        """Construct isolated container CLI invocation arguments (R22/R23)."""
        c_name = self.container_name()
        cli = [
            "docker",
            "run",
            "-d",  # detach
            "--name",
            c_name,
            "--label",
            f"rdtools.run_id={self.run_id}",
            "--label",
            f"rdtools.attempt={self.attempt}",
            "--user",
            self.user,
            "-v",
            f"{workspace_path}:/workspace:rw",
            "-w",
            "/workspace",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=512m",
            f"--cpus={self.cpus}",
            f"--memory={self.memory}",
            f"--pids-limit={self.pids_limit}",
            f"--network={self.network}",
        ]

        if self.read_only_rootfs:
            cli.append("--read-only")

        # Inject only explicit environment variables
        for k, v in env.items():
            cli.extend(["-e", f"{k}={v}"])

        cli.append(self.image)
        cli.append(command)
        cli.extend(args)
        return cli

    async def start(
        self,
        *,
        run_id: uuid.UUID,
        attempt: int,
        workspace_path: str,
        command: str,
        args: list[str],
        env: dict[str, str],
    ) -> None:
        self.run_id = run_id
        self.attempt = attempt

        cmd_args = self.build_docker_run_args(
            workspace_path=workspace_path,
            command=command,
            args=args,
            env=env,
        )

        logger.info("Spawning container for run %s attempt %d", run_id, attempt)
        # Execute container launch
        proc = await asyncio.create_subprocess_exec(
            cmd_args[0],
            *cmd_args[1:],
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            err_msg = stderr.decode(errors="replace").strip()
            raise RuntimeError(f"Failed to spawn container: {err_msg}")

        self.container_id = stdout.decode().strip()

    async def wait(self) -> int:
        if not self.container_id:
            return 0
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "wait",
            self.container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        try:
            return int(stdout.decode().strip())
        except ValueError:
            return 1

    async def stop(self) -> None:
        if not self.container_id:
            return
        # Precise cancellation: targeted by exact container_id or run/attempt tag
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "stop",
            "-t",
            "3",
            self.container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

    async def kill(self) -> None:
        if not self.container_id:
            return
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "kill",
            self.container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()

    async def cleanup(self) -> None:
        if not self.container_id:
            return
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            self.container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        self.container_id = None
