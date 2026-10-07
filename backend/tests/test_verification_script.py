"""Exercise the real gate runner with offline command stand-ins."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest


SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "docs/plans/2026-09-28-jira-replacement/verify-all.sh"
)


@pytest.fixture
def gate_runner(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "commands.jsonl"
    stub = bin_dir / "stub"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, pathlib, sys\n"
        "name = pathlib.Path(sys.argv[0]).name\n"
        "with open(os.environ['GATE_TEST_LOG'], 'a') as f:\n"
        "    f.write(json.dumps([name, *sys.argv[1:]]) + '\\n')\n"
        "if name == 'docker': print('true')\n"
        "if name == 'uv' and 'pytest' in sys.argv:\n"
        "    print(os.environ.get('GATE_TEST_PG_OUTPUT', '1 passed'))\n"
        "if os.environ.get('GATE_TEST_FAIL') == name: sys.exit(1)\n"
    )
    stub.chmod(0o755)
    for name in ("uv", "npm", "docker", "git"):
        (bin_dir / name).symlink_to(stub)

    def run(*args, fail=None, pg_output=None):
        env = os.environ | {
            "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
            "GATE_TEST_LOG": str(log),
            "TMPDIR": str(tmp_path),
            # Keep pass-result cache bookkeeping out of the repo's
            # eval-artifacts (script writes there after each passing gate).
            "VERIFY_GATE_CACHE_DIR": str(tmp_path / "gate-cache"),
        }
        if fail:
            env["GATE_TEST_FAIL"] = fail
        if pg_output:
            env["GATE_TEST_PG_OUTPUT"] = pg_output
        result = subprocess.run(
            ["bash", str(SCRIPT), *args],
            env=env,
            text=True,
            capture_output=True,
            timeout=15,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return result, calls

    return run


REPO_ROOT = SCRIPT.parents[3]
# With the stubbed `git` (prints nothing), HEAD_SHA resolves empty and the
# cache prelude is just the rev-parse; real runs also add status --porcelain.
CACHE_PRELUDE_CALLS = [
    ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
]


def test_selected_gates_do_not_run_unrelated_suites(gate_runner):
    result, calls = gate_runner("--gates", "BE,TYPE")
    assert result.returncode == 0, result.stdout + result.stderr
    # The cache-key prelude (git rev-parse/status) plus exactly the two
    # selected suites; nothing unrelated.
    assert [c for c in calls if c[0] == "uv"] == [
        ["uv", "run", "--extra", "dev", "pytest", "-q", "--durations=30"],
        ["uv", "run", "pyright", "app", "scripts", "evals"],
    ]
    assert [c for c in calls if c[0] != "uv"] == CACHE_PRELUDE_CALLS
    assert "Partial verification" in result.stdout
    assert "Elapsed" in result.stdout


def test_api_gate_checks_generation_without_rejecting_uncommitted_schema(gate_runner):
    schema = SCRIPT.parents[3] / "frontend/src/api/generated/schema.d.ts"
    before = schema.read_bytes()
    result, calls = gate_runner("--gates", "API", fail="git")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [c for c in calls if c[0] == "npm"] == [
        ["npm", "run", "--silent", "generate:api-types"]
    ]
    assert [c for c in calls if c[0] != "npm"] == CACHE_PRELUDE_CALLS
    assert schema.read_bytes() == before


def test_unknown_gate_is_rejected_before_any_command(gate_runner):
    result, calls = gate_runner("--gates", "TYPO")
    assert result.returncode == 2
    assert calls == []


def test_failure_is_not_hidden_in_timed_summary(gate_runner):
    result, calls = gate_runner("--gates", "BE,TYPE", fail="uv")
    assert result.returncode == 1
    assert [c for c in calls if c[0] == "uv"] == [
        ["uv", "run", "--extra", "dev", "pytest", "-q", "--durations=30"],
        ["uv", "run", "pyright", "app", "scripts", "evals"],
    ]
    assert [c for c in calls if c[0] != "uv"] == CACHE_PRELUDE_CALLS
    assert "FAIL  BE" in result.stdout


def test_default_keeps_all_gates(gate_runner):
    result, calls = gate_runner()
    assert result.returncode == 0, result.stdout + result.stderr
    assert any("test:e2e" in call for call in calls)
    assert any("tests/postgres" in call for call in calls)
    assert any(any(arg.startswith("--cov=") for arg in call) for call in calls)
    assert "Full verification" in result.stdout


def test_postgres_pipeline_preserves_test_failure(gate_runner):
    result, calls = gate_runner("--gates", "PG", fail="uv")
    assert result.returncode == 1
    assert any("tests/postgres" in call for call in calls)
    assert "FAIL  PG" in result.stdout


def test_skipped_postgres_still_fails(gate_runner):
    result, _ = gate_runner("--gates", "PG", pg_output="1 skipped")
    assert result.returncode == 1
    assert "PostgreSQL tests were skipped" in result.stdout


def test_skip_e2e_is_explicitly_partial(gate_runner):
    result, calls = gate_runner("--skip-e2e")
    assert result.returncode == 0
    assert not any("test:e2e" in call for call in calls)
    assert "Partial verification" in result.stdout


ALL_GATES = [
    "BE", "BE-COV", "COMPILE", "TYPE", "LINT", "EVAL", "MIG", "PG", "API",
    "FE-LINT", "FE-TEST", "FE-TYPE", "FE-BUILD", "E2E",
]


def _ancestor_repo(tmp_path):
    """Real git repo with the gate scripts at <repo>/docs/plans/... so the
    script's ROOT resolves to the temp repo; uv/npm/docker are stubbed but
    git stays real so rev-parse/status/diff operate on the temp history."""
    repo = tmp_path / "repo"
    plan_dir = repo / "docs/plans/2026-09-28-jira-replacement"
    plan_dir.mkdir(parents=True)
    for name in ("verify-all.sh", "gate-cache.py", "select-gates.py"):
        shutil.copy(SCRIPT.parent / name, plan_dir / name)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "commands.jsonl"
    stub = bin_dir / "stub"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, pathlib, sys\n"
        "name = pathlib.Path(sys.argv[0]).name\n"
        "with open(os.environ['GATE_TEST_LOG'], 'a') as f:\n"
        "    f.write(json.dumps([name, *sys.argv[1:]]) + '\\n')\n"
        "if name == 'docker': print('true')\n"
        "if os.environ.get('GATE_TEST_FAIL') == name: sys.exit(1)\n"
    )
    stub.chmod(0o755)
    for name in ("uv", "npm", "docker"):
        (bin_dir / name).symlink_to(stub)

    env = os.environ | {
        "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"],
        "GATE_TEST_LOG": str(log),
        "TMPDIR": str(tmp_path),
        "VERIFY_GATE_CACHE_DIR": str(repo / "eval-artifacts/gate-cache"),
        "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
        "GIT_CONFIG_SYSTEM": str(tmp_path / "gitconfig"),
    }

    def git(*args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(repo), *args], env=env, text=True, capture_output=True
        )
        assert proc.returncode == 0, proc.stderr
        return proc.stdout.strip()

    (repo / "backend/app").mkdir(parents=True)
    (repo / "backend/app/__init__.py").write_text("")
    # Minimal frontend so the FE-*/API/E2E gate commands (stubbed) have their cwd.
    (repo / "frontend/src/api/generated").mkdir(parents=True)
    (repo / "frontend/src/api/generated/schema.d.ts").write_text("export {};\n")
    (repo / "frontend/package.json").write_text("{}\n")
    # Keep the (untracked) cache dir from dirtying the tree, like the real repo.
    (repo / ".gitignore").write_text("eval-artifacts/\n")
    git("init", "-q")
    git("config", "user.email", "gates@example.com")
    git("config", "user.name", "Gate Test")
    git("add", "-A")
    git("commit", "-q", "-m", "base")

    def commit_file(rel: str, content: str, message: str) -> str:
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    return SimpleNamespace(repo=repo, env=env, log=log, git=git, commit_file=commit_file)


def _write_full_pass_cache(repo: Path, sha: str) -> None:
    cache = repo / "eval-artifacts/gate-cache"
    cache.mkdir(parents=True, exist_ok=True)
    payload = {
        "gates": {
            gate: {
                "status": "pass",
                "seconds": "12",
                "log_summary": f"{gate} ok",
                "specs": "ALL",
                "recorded_at": "2026-10-07T00:00:00",
            }
            for gate in ALL_GATES
        }
    }
    (cache / f"{sha}.json").write_text(json.dumps(payload))


def _run_in(repo: SimpleNamespace, *args: str, timeout: int = 30):
    result = subprocess.run(
        ["bash", str(repo.repo / "docs/plans/2026-09-28-jira-replacement/verify-all.sh"), *args],
        env=repo.env,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    calls = (
        [json.loads(line) for line in repo.log.read_text().splitlines()]
        if repo.log.exists()
        else []
    )
    return result, calls


@pytest.fixture
def ancestor_repo(tmp_path):
    repo = _ancestor_repo(tmp_path)
    sha_a = repo.commit_file("docs/design.md", "v1\n", "docs v1")
    _write_full_pass_cache(repo.repo, sha_a)
    repo.sha_a = sha_a
    return repo


def test_reuse_falls_back_to_cached_ancestor_for_docs_only_head(ancestor_repo):
    # HEAD (docs-only) has no cache of its own; the nearest cached ancestor
    # differs only in docs/, so every gate is answered from that ancestor.
    sha_head = ancestor_repo.commit_file("docs/design.md", "v2\n", "docs v2")
    assert sha_head != ancestor_repo.sha_a
    result, calls = _run_in(ancestor_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    # No gate command ran at all: every result came from the ancestor cache.
    assert calls == []
    assert f"复用自 {ancestor_repo.sha_a}，之后仅有文档改动" in result.stdout
    assert "Gate reuse: " in result.stdout
    for gate in ALL_GATES:
        assert f"REUSE  {gate}" in result.stdout


def test_reuse_does_not_fall_back_when_code_changed_since_ancestor(ancestor_repo):
    ancestor_repo.commit_file("backend/app/boom.py", "x = 1\n", "code change")
    result, calls = _run_in(ancestor_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    # Gates genuinely re-ran (uv stub) instead of reusing the stale ancestor.
    assert any(call[0] == "uv" for call in calls)
    assert "Gate reuse: " not in result.stdout
    assert "PASS  BE" in result.stdout


def test_reuse_ignored_when_tree_is_dirty(ancestor_repo):
    (ancestor_repo.repo / "docs/design.md").write_text("uncommitted\n")
    result, calls = _run_in(ancestor_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "--reuse ignored" in result.stdout
    assert any(call[0] == "uv" for call in calls)
    assert "Gate reuse: " not in result.stdout
