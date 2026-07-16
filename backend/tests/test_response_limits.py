"""Bounded source and coding-agent response tests."""

import subprocess
import uuid

import httpx
import pytest

from app.code_agent.router import _sanitize_event
from app.git.service import GitService


@pytest.mark.asyncio
async def test_git_blob_rejects_large_file(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
    (repo / "large.txt").write_bytes(b"x" * (1024 * 1024 + 1))
    subprocess.run(["git", "add", "large.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "large"], cwd=repo, check=True)

    with pytest.raises(RuntimeError, match="在线查看限制"):
        await GitService.get_file_content(repo, "HEAD", "large.txt")


@pytest.mark.asyncio
async def test_git_ref_rejects_option_injection(tmp_path):
    with pytest.raises(RuntimeError, match="Git ref"):
        await GitService.list_commits(tmp_path, "--output=/tmp/pwned")


def test_agent_event_redacts_nested_secrets_and_truncates_text():
    result = _sanitize_event({
        "nested": {"authorization": "Bearer secret", "token": "abc"},
        "output": "x" * 20_001,
    })
    assert result["nested"] == {"authorization": "***", "token": "***"}
    assert result["output"].endswith("...[truncated]")
    assert len(result["output"]) < 20_100
