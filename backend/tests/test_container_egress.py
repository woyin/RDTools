"""Container egress whitelist and env stripping tests (R25)."""

import uuid

import pytest

from app.code_agent.executors.container import ContainerExecutor


def _executor(**overrides) -> ContainerExecutor:
    return ContainerExecutor(**overrides)


def _args(executor: ContainerExecutor, env: dict[str, str] | None = None) -> list[str]:
    executor.run_id = uuid.uuid4()
    executor.attempt = 1
    return executor.build_docker_run_args(
        workspace_path="/tmp/ws",
        command="bash",
        args=["-c", "true"],
        env=env or {},
    )


def test_default_network_is_fully_offline():
    executor = _executor()
    assert executor.network == "none"
    assert "--network=none" in _args(executor)
    # No proxy env in offline mode.
    assert not executor.build_proxy_env()


def test_restricted_mode_requires_egress_proxy():
    with pytest.raises(ValueError, match="egress_proxy_url"):
        _executor(network="restricted").build_network_args()


def test_restricted_mode_builds_allowlist_proxy_env():
    executor = _executor(
        network="restricted",
        allowed_egress_hosts=["api.anthropic.com", "pypi.org"],
        egress_proxy_url="http://egress-proxy:3128",
    )
    assert executor.build_network_args() == ["--network=restricted"]
    proxy_env = executor.build_proxy_env()
    assert proxy_env["HTTPS_PROXY"] == "http://egress-proxy:3128"
    assert "api.anthropic.com" in proxy_env["NO_PROXY"]
    assert "pypi.org" in proxy_env["NO_PROXY"]
    args = _args(executor)
    joined = " ".join(args)
    assert "HTTPS_PROXY=http://egress-proxy:3128" in joined
    assert "NO_PROXY=" in joined and "api.anthropic.com" in joined


def test_unknown_network_mode_rejected():
    with pytest.raises(ValueError, match="unsupported container network mode"):
        _executor(network="host")


def test_forbidden_env_variables_never_reach_container():
    executor = _executor()
    env = {
        "PATH": "/usr/bin",
        "LANG": "C.UTF-8",
        "OPENAI_API_KEY": "sk-leak",
        "ANTHROPIC_API_KEY": "sk-ant-leak",
        "RDTOOLS_JWT_SECRET": "jwt-leak",
        "AWS_SECRET_ACCESS_KEY": "aws-leak",
        "DATABASE_URL": "postgres://leak",
        "MY_SERVICE_TOKEN": "token-leak",
        "ADMIN_PASSWORD": "pw-leak",
    }
    filtered = executor.filter_container_env(env)
    assert set(filtered) == {"PATH", "LANG"}
    # Args carry only safe variables.
    args = _args(executor, env)
    joined = " ".join(args)
    for secret in ("sk-leak", "sk-ant-leak", "jwt-leak", "aws-leak", "postgres://leak", "token-leak", "pw-leak"):
        assert secret not in joined


def test_forbidden_key_check_is_case_insensitive_and_pattern_based():
    assert ContainerExecutor.is_forbidden_container_env_key("my_db_secret")
    assert ContainerExecutor.is_forbidden_container_env_key("SERVICE_PASSWORD")
    assert ContainerExecutor.is_forbidden_container_env_key("database_url")
    assert not ContainerExecutor.is_forbidden_container_env_key("PIP_INDEX_URL")


def test_isolation_boundaries_still_enforced():
    executor = _executor()
    joined = " ".join(_args(executor))
    assert "--read-only" in joined
    assert "--user" in joined and "1000:1000" in joined
    assert "/workspace:rw" in joined
    assert "docker.sock" not in joined
    assert "--tmpfs" in joined and "/tmp:rw,noexec,nosuid" in joined
