"""Container-isolated execution adapter for coding agent attempts (R22/R25).

Uses container specifications:
- Labels container with run_id and attempt number for exact tracking.
- Mounts only the dedicated workspace path; never mounts host /, home, or docker.sock.
- Runs with read-only rootfs and separate /tmp tmpfs mount.
- Enforces non-root user (UID 1000).
- Cleans up containers upon attempt completion.
- R25 egress governance: default network ``none``; ``restricted`` mode routes
  HTTP(S) through an explicit egress proxy allowlist (per-host), and the
  container environment is stripped of secret-bearing variables.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from pathlib import Path

from app.code_agent.executors.base import BaseExecutor

logger = logging.getLogger("app.code_agent.executors.container")


class ContainerExecutor(BaseExecutor):
    """Executes coding attempts inside isolated OCI containers."""

    #: Environment variable name patterns that must NEVER reach a container
    #: (R25): any platform credential would let escaped code reach the host
    #: platform, models, or infrastructure.
    FORBIDDEN_CONTAINER_ENV_PATTERNS: tuple[str, ...] = (
        "SECRET",
        "TOKEN",
        "PASSWORD",
        "PASSWD",
        "DATABASE_URL",
        "JWT",
        "REDIS",
        "OPENAI_",
        "ANTHROPIC_",
        "AWS_",
        "GCP_",
        "AZURE_",
        "RDTOOLS_",
        "ADMIN_",
    )
    #: Bare names that are forbidden even without a pattern hit.
    FORBIDDEN_CONTAINER_ENV_KEYS: frozenset[str] = frozenset({
        "SECRET_KEY",
        "DATABASE_URL",
        "POSTGRES_PASSWORD",
    })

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
        allowed_egress_hosts: list[str] | None = None,
        egress_proxy_url: str | None = None,
    ) -> None:
        self.image = image
        self.read_only_rootfs = read_only_rootfs
        self.user = user
        self.cpus = cpus
        self.memory = memory
        self.pids_limit = pids_limit
        if network not in ("none", "restricted", "bridge"):
            raise ValueError(f"unsupported container network mode: {network!r}")
        self.network = network
        self.allowed_egress_hosts = list(allowed_egress_hosts or [])
        self.egress_proxy_url = egress_proxy_url

        self.container_id: str | None = None
        self.run_id: uuid.UUID | None = None
        self.attempt: int = 1
        self._proc: asyncio.subprocess.Process | None = None

    @property
    def stdio_process(self) -> asyncio.subprocess.Process | None:
        return self._proc

    @classmethod
    def is_forbidden_container_env_key(cls, key: str) -> bool:
        """R25: a key reaching the container must carry no platform secret."""
        upper = key.upper()
        if upper in cls.FORBIDDEN_CONTAINER_ENV_KEYS:
            return True
        return any(pattern in upper for pattern in cls.FORBIDDEN_CONTAINER_ENV_PATTERNS)

    @classmethod
    def filter_container_env(cls, env: dict[str, str]) -> dict[str, str]:
        """Strip every secret-bearing variable before container injection.

        Rejected keys are recorded on the instance-level log (names only,
        never values) so audits can verify no credential leaked.
        """
        safe: dict[str, str] = {}
        for key, value in env.items():
            if cls.is_forbidden_container_env_key(key):
                logger.warning(
                    "dropped forbidden container env variable (name only): %s", key
                )
                continue
            safe[key] = value
        return safe

    def build_network_args(self) -> list[str]:
        """R25 egress governance args.

        - ``none`` (default): fully offline — no DNS, no routes.
        - ``restricted``: dedicated internal network; all HTTP(S) egress must
          pass the configured allowlist proxy. The proxy URL and a NO_PROXY
          list of internal hosts are injected as environment variables in
          :meth:`build_docker_run_args`, so direct connections to non-allowed
          hosts fail closed.
        - ``bridge``: explicit opt-in for trusted local development.
        """
        if self.network == "restricted" and not self.egress_proxy_url:
            raise ValueError(
                "restricted network mode requires an egress_proxy_url "
                "so that only allowlisted hosts are reachable"
            )
        return [f"--network={self.network}"]

    def build_proxy_env(self) -> dict[str, str]:
        """Proxy environment injected in restricted mode (allowlist per host)."""
        if self.network != "restricted":
            return {}
        no_proxy = ",".join(
            ["localhost", "127.0.0.1", ".svc", "*.internal", *self.allowed_egress_hosts]
        )
        return {
            "HTTP_PROXY": self.egress_proxy_url or "",
            "HTTPS_PROXY": self.egress_proxy_url or "",
            "NO_PROXY": no_proxy,
            "http_proxy": self.egress_proxy_url or "",
            "https_proxy": self.egress_proxy_url or "",
            "no_proxy": no_proxy,
        }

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
        env = self.filter_container_env(env)
        # Never copy host paths into the container's search path or home.
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
        env["HOME"] = "/home/coder"
        env["TMPDIR"] = "/tmp"
        env.update(self.build_proxy_env())
        cli = [
            "docker",
            "run",
            "-d",  # detach
            "-i",  # keep the ACP stdin stream open for docker attach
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
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            *self.build_network_args(),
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
        workspace_path = str(Path(workspace_path).expanduser().resolve(strict=True))
        if not Path(workspace_path).is_dir():
            raise ValueError("container workspace must be an existing directory")

        cmd_args = self.build_docker_run_args(
            workspace_path=workspace_path,
            command=command,
            args=args,
            env=env,
        )

        logger.info("Spawning container for run %s attempt %d", run_id, attempt)
        # Execute container launch
        proc = await asyncio.create_subprocess_exec(
            cmd_args[0], *cmd_args[1:],
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            # Docker errors are not copied into persisted run data; they may
            # contain host-specific paths and configuration details.
            raise RuntimeError(f"Failed to spawn container ({proc.returncode})")

        self.container_id = stdout.decode().strip()
        if not self.container_id:
            raise RuntimeError("Docker returned no container identity")
        try:
            self._proc = await asyncio.create_subprocess_exec(
                "docker", "attach", "--sig-proxy=false", self.container_id,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except Exception:
            await self.cleanup()
            raise

    async def wait(self) -> int:
        if self._proc is not None:
            await self._proc.wait()
        if not self.container_id:
            return self._proc.returncode if self._proc and self._proc.returncode is not None else 0
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "wait",
            self.container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"Could not read container exit status ({proc.returncode})")
        try:
            return int(stdout.decode().strip())
        except ValueError as exc:
            raise RuntimeError("Docker returned an invalid container exit status") from exc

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
        if self._proc is not None and self._proc.returncode is None:
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except TimeoutError:
                self._proc.kill()
                await self._proc.wait()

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
        if self._proc is not None and self._proc.returncode is None:
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5)
            except TimeoutError:
                self._proc.kill()
                await self._proc.wait()

    async def cleanup(self) -> None:
        try:
            if self.container_id:
                proc = await asyncio.create_subprocess_exec(
                    "docker", "rm", "-f", self.container_id,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
        finally:
            if self._proc is not None and self._proc.returncode is None:
                self._proc.kill()
                await self._proc.wait()
            self._proc = None
            self.container_id = None
