"""Exercise the real gate runner with offline command stand-ins."""

import json
import os
from pathlib import Path
import subprocess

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
