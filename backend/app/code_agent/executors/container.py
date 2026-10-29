"""Container-isolated execution adapter for coding agent attempts (R22/R25).

Uses container specifications:
- Labels container with run_id and attempt number for exact tracking.
- Mounts only the dedicated workspace path; never mounts host /, home, or docker.sock.
- Runs with read-only rootfs and separate /tmp tmpfs mount.
- Enforces non-root user (UID 1000).
- Cleans up containers upon attempt completion.
- R25 egress governance: default network ``none``; ``restricted`` mode puts
  the coding container on an attempt-specific internal network with a model
  credential sidecar, and strips platform credentials from its environment.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import tempfile
import time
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
        proxy_image: str = "rdtools-model-proxy:0.1.0",
        model_upstream_base_url: str | None = None,
        model_upstream_api_key: str | None = None,
        model_name: str | None = None,
        egress_network: str = "rdtools-sandbox-egress",
        credential_ttl_seconds: int = 1800,
        proxy_test_response: bool = False,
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
        self.proxy_image = proxy_image
        self.model_upstream_base_url = model_upstream_base_url
        self.model_upstream_api_key = model_upstream_api_key
        self.model_name = model_name or ""
        self.egress_network = egress_network
        self.credential_ttl_seconds = credential_ttl_seconds
        self.proxy_test_response = proxy_test_response

        self.container_id: str | None = None
        self.proxy_container_id: str | None = None
        self.network_name: str | None = None
        self.run_id: uuid.UUID | None = None
        self.attempt: int = 1
        self._proc: asyncio.subprocess.Process | None = None
        self._attempt_token: str | None = None
        self._expires_at: float | None = None
        self._secret_file: Path | None = None
        self._secret_directory: Path | None = None

        if credential_ttl_seconds <= 0:
            raise ValueError("model proxy credential TTL must be positive")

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
        """Select a network whose routes match the configured trust boundary."""
        if self.network == "restricted":
            if not self.network_name:
                raise ValueError("restricted network must be created before the coding container")
            return [f"--network={self.network_name}"]
        return [f"--network={self.network}"]

    def build_proxy_env(self) -> dict[str, str]:
        """Expose only the short-lived attempt credential to the coding process."""
        if self.network != "restricted" or self._attempt_token is None:
            return {}
        return {
            "OPENAI_BASE_URL": "http://model-proxy:8080/v1",
            "OPENAI_API_BASE": "http://model-proxy:8080/v1",
            "OPENAI_API_KEY": self._attempt_token,
            "OPENAI_MODEL": self.model_name,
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
        env.update({key: value for key, value in self.build_proxy_env().items() if value})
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

        try:
            if self.network == "restricted":
                await self._start_model_proxy(workspace_path)

            cmd_args = self.build_docker_run_args(
                workspace_path=workspace_path,
                command=command,
                args=args,
                env=env,
            )

            logger.info("Spawning container for run %s attempt %d", run_id, attempt)
            stdout = await self._docker(*cmd_args[1:])
            self.container_id = stdout.strip()
            if not self.container_id:
                raise RuntimeError("Docker returned no container identity")

            self._proc = await asyncio.create_subprocess_exec(
                "docker", "attach", "--sig-proxy=false", self.container_id,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except Exception:
            try:
                await self.cleanup()
            except Exception as cleanup_error:  # noqa: BLE001
                logger.error(
                    "cleanup after container startup failed (%s)",
                    type(cleanup_error).__name__,
                )
            raise

    async def _docker(self, *args: str, check: bool = True) -> str:
        """Run Docker without exposing daemon diagnostics or injected values."""
        proc = await asyncio.create_subprocess_exec(
            "docker", *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        if check and proc.returncode != 0:
            raise RuntimeError(f"Docker operation failed ({proc.returncode})")
        return stdout.decode(errors="replace")

    async def _ensure_egress_network(self) -> None:
        inspect = await self._docker("network", "inspect", self.egress_network, check=False)
        details_list = json.loads(inspect or "[]")
        if details_list:
            details = details_list[0]
            if details.get("Internal"):
                raise RuntimeError("model egress network must allow external routing")
            return

        await self._docker(
            "network", "create", "--driver", "bridge", "--attachable", self.egress_network,
            check=False,
        )
        inspect = await self._docker("network", "inspect", self.egress_network, check=False)
        details_list = json.loads(inspect or "[]")
        if not details_list:
            raise RuntimeError("could not prepare model egress network")
        details = details_list[0]
        if details.get("Internal"):
            raise RuntimeError("model egress network must allow external routing")

    async def _start_model_proxy(self, workspace_path: str) -> None:
        """Create an attempt-scoped proxy and private coding-agent network."""
        from app.code_agent.model_proxy import validate_upstream_base_url

        if not self.model_upstream_base_url or not self.model_upstream_api_key:
            raise ValueError("restricted model access requires an upstream URL and API key")
        run_id = self.run_id
        if run_id is None:
            raise RuntimeError("restricted model proxy requires a coding run identity")
        validate_upstream_base_url(
            self.model_upstream_base_url, set(self.allowed_egress_hosts),
        )
        if not self.model_name:
            raise ValueError("restricted model access requires a model name")

        self._attempt_token = secrets.token_urlsafe(32)
        self._expires_at = time.time() + self.credential_ttl_seconds
        self.network_name = (
            f"rdtools-a-{run_id.hex[:20]}-{self.attempt}-{secrets.token_hex(3)}"
        )
        proxy_name = f"rdtools-proxy-{run_id.hex[:16]}-{self.attempt}-{secrets.token_hex(3)}"

        await self._ensure_egress_network()
        await self._docker(
            "network", "create", "--driver", "bridge", "--internal", self.network_name,
        )

        secret_directory = Path(tempfile.mkdtemp(
            prefix=".rdtools-model-proxy-", dir=Path(workspace_path).parent,
        ))
        self._secret_directory = secret_directory
        self._secret_file = secret_directory / "upstream-key"
        self._secret_file.write_text(self.model_upstream_api_key, encoding="utf-8")
        # Docker mounts the file itself into a non-root sidecar. The containing
        # directory stays host-private and is not part of the coding workspace.
        self._secret_file.chmod(0o444)

        args = [
            "run", "--detach", "--name", proxy_name,
            "--label", f"rdtools.run_id={self.run_id}",
            "--label", f"rdtools.attempt={self.attempt}",
            "--user", "1000:1000",
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
            "--cpus=0.5", "--memory=256m", "--pids-limit=32",
            "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--network", self.egress_network,
            "--mount",
            f"type=bind,src={self._secret_file.resolve()},dst=/run/secrets/model_api_key,readonly",
            "--env", f"MODEL_PROXY_UPSTREAM_BASE_URL={self.model_upstream_base_url}",
            "--env", f"MODEL_PROXY_ALLOWED_HOSTS={','.join(sorted(self.allowed_egress_hosts))}",
            "--env", f"MODEL_PROXY_ATTEMPT_TOKEN={self._attempt_token}",
            "--env", f"MODEL_PROXY_EXPIRES_AT={self._expires_at}",
        ]
        if self.proxy_test_response:
            args.extend(["--env", "MODEL_PROXY_TEST_RESPONSE=1"])
        args.append(self.proxy_image)
        self.proxy_container_id = (await self._docker(*args)).strip()
        if not self.proxy_container_id:
            raise RuntimeError("Docker returned no model proxy identity")
        await self._docker(
            "network", "connect", "--alias", "model-proxy",
            self.network_name, self.proxy_container_id,
        )
        for _ in range(50):
            ready = await self._docker(
                "exec", self.proxy_container_id, "python3", "-c",
                "import socket; s=socket.create_connection(('127.0.0.1',8080),.2); s.close(); print('ready')",
                check=False,
            )
            if ready.strip() == "ready":
                return
            await asyncio.sleep(0.1)
        raise RuntimeError("model proxy failed its readiness check")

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
        """Remove attempt-scoped containers, credentials and the private network."""
        await self._remove_containers()
        await self._stop_local_process()
        self._proc = None
        self.container_id = None
        self.proxy_container_id = None
        secret_cleanup_error = self._remove_credentials()
        await self._remove_network()
        self.network_name = None
        self._attempt_token = None
        self._expires_at = None
        self._secret_file = None
        self._secret_directory = None
        if secret_cleanup_error:
            raise RuntimeError("could not remove temporary model credential") from secret_cleanup_error

    async def _remove_containers(self) -> None:
        """Force-remove the run and proxy containers, logging failures."""
        for container_id in (self.container_id, self.proxy_container_id):
            if not container_id:
                continue
            try:
                await self._docker("rm", "-f", container_id, check=False)
            except Exception as docker_error:  # noqa: BLE001
                logger.warning(
                    "container cleanup failed (%s)", type(docker_error).__name__,
                )

    async def _stop_local_process(self) -> None:
        """Kill the local docker CLI process while it is still running."""
        if self._proc is None or self._proc.returncode is not None:
            return
        try:
            self._proc.kill()
            await self._proc.wait()
        except ProcessLookupError:
            pass

    def _remove_credentials(self) -> OSError | None:
        """Delete the temporary credential file and directory; return a file error."""
        secret_cleanup_error: OSError | None = None
        if self._secret_file:
            try:
                self._secret_file.unlink(missing_ok=True)
            except OSError as secret_error:
                secret_cleanup_error = secret_error
                logger.error(
                    "could not remove temporary model credential (%s)",
                    type(secret_error).__name__,
                )
        if self._secret_directory:
            try:
                self._secret_directory.rmdir()
            except OSError as directory_error:
                logger.error(
                    "could not remove temporary model credential directory (%s)",
                    type(directory_error).__name__,
                )
        return secret_cleanup_error

    async def _remove_network(self) -> None:
        """Remove the attempt-scoped private network, logging failures."""
        if not self.network_name:
            return
        try:
            await self._docker("network", "rm", self.network_name, check=False)
        except Exception as docker_error:  # noqa: BLE001
            logger.warning(
                "attempt network cleanup failed (%s)", type(docker_error).__name__,
            )
