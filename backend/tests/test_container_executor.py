"""Tests for R22: container executor isolation and CLI construction."""

import uuid
import pytest

from app.core.config import CodeAgentConfig
from app.code_agent.executors.container import ContainerExecutor


@pytest.mark.parametrize("mode", ["container", "trusted_local"])
def test_executor_mode_is_an_explicit_code_agent_setting(mode):
    config = CodeAgentConfig(executor_mode=mode)
    assert config.executor_mode == mode


def test_unknown_executor_mode_is_rejected():
    with pytest.raises(ValueError):
        CodeAgentConfig(executor_mode="implicit_fallback")


def test_container_name_and_labels_tagged_with_run_and_attempt():
    run_id = uuid.uuid4()
    executor = ContainerExecutor()
    executor.run_id = run_id
    executor.attempt = 2

    assert executor.container_name() == f"rdtools-run-{run_id}-att-2"


def test_build_docker_run_args_enforces_isolation_boundaries():
    """R22: Container executor mounts only workspace, uses non-root and read-only rootfs."""
    run_id = uuid.uuid4()
    executor = ContainerExecutor(
        image="custom-sandbox:v1",
        read_only_rootfs=True,
        user="1000:1000",
    )
    executor.run_id = run_id
    executor.attempt = 1

    cli = executor.build_docker_run_args(
        workspace_path="/tmp/test-workspace-123",
        command="claude",
        args=["--acp"],
        env={"ANTHROPIC_API_KEY": "sk-ant-test", "PATH": "/usr/local/bin:/usr/bin"},
    )
    # 1. Correct flags
    assert "docker" == cli[0]
    assert "run" == cli[1]
    assert "-d" in cli
    assert "--read-only" in cli
    assert "--name" in cli
    assert f"rdtools-run-{run_id}-att-1" in cli

    # 2. Labels for tracking
    assert f"rdtools.run_id={run_id}" in cli
    assert "rdtools.attempt=1" in cli

    # 3. Non-root user
    assert "--user" in cli
    user_idx = cli.index("--user")
    assert cli[user_idx + 1] == "1000:1000"

    # 4. Strict workspace mount only (no host root, home or docker.sock)
    v_idx = cli.index("-v")
    assert cli[v_idx + 1] == "/tmp/test-workspace-123:/workspace:rw"
    assert "/var/run/docker.sock" not in " ".join(cli)
    assert "/root" not in " ".join(cli)

    # 5. Environment variables: R25 strips platform credentials; only safe
    #    variables (e.g. PATH) reach the container.
    assert "ANTHROPIC_API_KEY=sk-ant-test" not in cli
    assert "-e" in cli
    assert "PATH=/usr/local/bin:/usr/bin:/bin" in cli
    assert "HOME=/home/coder" in cli

    # 6. Target image and entrypoint
    assert "custom-sandbox:v1" in cli
    assert "claude" in cli
    assert "--acp" in cli


def test_build_docker_run_args_enforces_resource_and_network_limits():
    """R23: Container executor bounds CPU, memory, pids and network mode."""
    run_id = uuid.uuid4()
    executor = ContainerExecutor(
        cpus=1.5,
        memory="2g",
        pids_limit=150,
        network="none",
    )
    executor.run_id = run_id
    executor.attempt = 1

    cli = executor.build_docker_run_args(
        workspace_path="/tmp/test-workspace-456",
        command="claude",
        args=[],
        env={},
    )

    assert "--cpus=1.5" in cli
    assert "--memory=2g" in cli
    assert "--pids-limit=150" in cli
    assert "--network=none" in cli
