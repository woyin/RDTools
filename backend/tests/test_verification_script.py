"""Exercise the real gate runner with offline command stand-ins."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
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
# Content-key pathspecs are the same literals the script passes to git
# ls-files (the gate scripts live next to SCRIPT in real runs).
CACHE_KEY_PATHS = [
    "backend",
    "frontend",
    "compose.yaml",
    "pyrightconfig.json",
    ".github/workflows",
    str(SCRIPT),
    str(SCRIPT.parent / "gate-cache.py"),
    str(SCRIPT.parent / "select-gates.py"),
]
# With the stubbed `git` (exits 0, prints nothing) the content digest
# resolves to the empty selected-path set, so cache bookkeeping still works;
# the Python helper consumes that list without a second git command.
CACHE_PRELUDE_CALLS = [
    [
        "git",
        "-C",
        str(REPO_ROOT),
        "ls-files",
        "--cached",
        "--others",
        "--exclude-standard",
        "-z",
        "--",
        *CACHE_KEY_PATHS,
    ],
]


def test_selected_gates_do_not_run_unrelated_suites(gate_runner):
    result, calls = gate_runner("--gates", "BE,TYPE")
    assert result.returncode == 0, result.stdout + result.stderr
    # The cache-key prelude (one git call) plus exactly the two selected
    # suites; nothing unrelated.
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
    # git fails in this run, so only the ls-files attempt happens and the
    # content key cannot be computed: caching stays off, gates still run.
    assert [c for c in calls if c[0] != "npm"] == CACHE_PRELUDE_CALLS[:1]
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


def _content_repo(tmp_path):
    """Real git repo with the gate scripts at <repo>/docs/plans/... so the
    script's ROOT resolves to the temp repo; uv/npm/docker are stubbed but
    git stays real so ls-files reads the temp worktree."""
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
def content_repo(tmp_path):
    repo = _content_repo(tmp_path)
    repo.commit_file("docs/design.md", "v1\n", "docs v1")
    return repo


def _gate_cache_files(repo: Path) -> list[Path]:
    return sorted((repo / "eval-artifacts/gate-cache").glob("content-*.json"))


def test_reuse_survives_uncommitted_docs_only_changes(content_repo):
    # First run records every gate under the current content key.
    result, calls = _run_in(content_repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(call[0] == "uv" for call in calls)
    cache_files = _gate_cache_files(content_repo.repo)
    assert len(cache_files) == 1
    # Docs-only edits — even uncommitted — do not change the content key.
    (content_repo.repo / "docs/design.md").write_text("v2 uncommitted\n")
    content_repo.log.write_text("")  # only observe the --reuse run's calls
    result, calls = _run_in(content_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    # No gate command ran at all: every result came from the content cache.
    assert calls == []
    for gate in ALL_GATES:
        assert f"REUSE  {gate}" in result.stdout
    # Same single cache file: the dirty docs state did not fork the key.
    assert _gate_cache_files(content_repo.repo) == cache_files


def test_committed_code_change_does_not_reuse(content_repo):
    result, _ = _run_in(content_repo)
    assert result.returncode == 0, result.stdout + result.stderr
    content_repo.commit_file("backend/app/boom.py", "x = 1\n", "code change")
    content_repo.log.write_text("")
    result, calls = _run_in(content_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    # Gates genuinely re-ran against the new content instead of reusing.
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  BE" not in result.stdout
    assert "PASS  BE" in result.stdout
    # The new content key got its own cache entry.
    assert len(_gate_cache_files(content_repo.repo)) == 2


def test_uncommitted_code_changes_do_not_reuse(content_repo):
    result, _ = _run_in(content_repo)
    assert result.returncode == 0, result.stdout + result.stderr
    # Modifying a tracked backend file without committing changes the key.
    (content_repo.repo / "backend/app/__init__.py").write_text("# dirty\n")
    content_repo.log.write_text("")
    result, calls = _run_in(content_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  BE" not in result.stdout
    # Adding an untracked backend file also invalidates the content key.
    (content_repo.repo / "backend/app/untracked_new.py").write_text("x = 2\n")
    content_repo.log.write_text("")
    result, calls = _run_in(content_repo, "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  BE" not in result.stdout


def test_editing_later_tracked_file_invalidates_cache(content_repo):
    """A changed filename set is not enough: every file's bytes must be hashed."""
    result, _ = _run_in(content_repo, "--gates", "FE-TYPE")
    assert result.returncode == 0, result.stdout + result.stderr
    (content_repo.repo / "frontend/src/api/generated/schema.d.ts").write_text(
        "export interface ChangedContract { title: string }\n"
    )
    content_repo.log.write_text("")
    result, calls = _run_in(content_repo, "--gates", "FE-TYPE", "--reuse")
    assert result.returncode == 0, result.stdout + result.stderr
    assert ["npm", "run", "--silent", "typecheck"] in calls
    assert "REUSE  FE-TYPE" not in result.stdout


def _run_type_gate(repo, *, reuse=False):
    repo.log.write_text("")
    args = ["--gates", "TYPE"]
    if reuse:
        args.append("--reuse")
    result, calls = _run_in(repo, *args)
    assert result.returncode == 0, result.stdout + result.stderr
    return result, calls


@pytest.mark.parametrize("tracked", [True, False])
@pytest.mark.parametrize("name", ["with space.py", "line\nbreak.py", 'quoted"path.py'])
def test_path_safe_content_hash_covers_tracked_and_untracked_files(content_repo, name, tracked):
    relative = f"backend/app/{name}"
    path = content_repo.repo / relative
    path.write_text("value = 1\n")
    if tracked:
        content_repo.git("add", "--", relative)
    _run_type_gate(content_repo)
    path.write_text("value = 2\n")
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout
    # Unchanged input still reuses, even with non-line-oriented names.
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert calls == []
    assert "REUSE  TYPE" in result.stdout


@pytest.mark.parametrize("staged", [True, False])
def test_tracked_deletion_invalidates_cache(content_repo, staged):
    relative = "frontend/src/api/generated/schema.d.ts"
    _run_type_gate(content_repo)
    if staged:
        content_repo.git("rm", "--", relative)
    else:
        (content_repo.repo / relative).unlink()
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert calls == []
    assert "REUSE  TYPE" in result.stdout


@pytest.mark.parametrize("relative", [
    "pyrightconfig.json",
    ".github/workflows/ci.yml",
    "compose.yaml",
    "backend/pyproject.toml",
    "backend/uv.lock",
    "frontend/package-lock.json",
])
def test_verification_config_edits_invalidate_cache(content_repo, relative):
    content_repo.commit_file(relative, "version = 1\n", "config baseline")
    _run_type_gate(content_repo)
    (content_repo.repo / relative).write_text("version = 2\n")
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout


@pytest.mark.parametrize("name", ["verify-all.sh", "gate-cache.py", "select-gates.py"])
def test_gate_tool_edits_invalidate_cache(content_repo, name):
    _run_type_gate(content_repo)
    path = content_repo.repo / "docs/plans/2026-09-28-jira-replacement" / name
    path.write_text(path.read_text() + "\n# gate tool changed\n")
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout


def test_content_hash_error_disables_reuse_and_recording(content_repo):
    _run_type_gate(content_repo)
    cache_files = _gate_cache_files(content_repo.repo)
    # A tracked file replaced by a directory cannot be safely content-hashed.
    path = content_repo.repo / "frontend/package.json"
    path.unlink()
    path.mkdir()
    for _ in range(2):
        result, calls = _run_type_gate(content_repo, reuse=True)
        assert "Gate cache disabled:" in result.stderr
        assert "REUSE  TYPE" not in result.stdout
        assert any(call[0] == "uv" for call in calls)
        assert _gate_cache_files(content_repo.repo) == cache_files


@pytest.mark.skipif(os.name != "posix", reason="POSIX executable/symlink semantics")
def test_executable_bit_change_invalidates_cache(content_repo):
    path = content_repo.repo / "backend/app/__init__.py"
    _run_type_gate(content_repo)
    path.chmod(0o755)
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlink semantics")
def test_symlink_target_change_invalidates_cache(content_repo):
    for name in ("a.py", "b.py"):
        content_repo.commit_file(f"backend/app/{name}", "value = 1\n", f"add {name}")
    path = content_repo.repo / "backend/app/alias.py"
    path.symlink_to("a.py")
    content_repo.git("add", "backend/app/alias.py")
    _run_type_gate(content_repo)
    path.unlink()
    path.symlink_to("b.py")
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert any(call[0] == "uv" for call in calls)
    assert "REUSE  TYPE" not in result.stdout


def _selected_gates(*paths):
    result = subprocess.run(
        [sys.executable, str(SCRIPT.parent / "select-gates.py"), str(REPO_ROOT)],
        input="\n".join(paths) + "\n",
        text=True,
        capture_output=True,
        check=True,
    )
    gates, specs = result.stdout.splitlines()
    return set(gates.split(",")), specs


FRONTEND_GATES = {"FE-LINT", "FE-TEST", "FE-TYPE", "FE-BUILD", "E2E"}


@pytest.mark.parametrize("path", ["frontend/package.json", "frontend/package-lock.json"])
def test_frontend_dependency_changes_select_contract_and_frontend_gates(path):
    gates, specs = _selected_gates(path)
    assert gates == FRONTEND_GATES | {"API"}
    assert specs == "ALL"


@pytest.mark.parametrize("path", [
    "frontend/eslint.config.js",
    "frontend/tsconfig.json",
    "frontend/tsconfig.app.json",
    "frontend/vite.config.js",
    "frontend/vitest.config.ts",
    "frontend/playwright.config.ts",
])
def test_frontend_tool_configs_select_all_affected_gates(path):
    gates, specs = _selected_gates(path)
    assert FRONTEND_GATES <= gates
    assert specs == "ALL"


@pytest.mark.parametrize("path", [
    "backend/pyproject.toml",
    "backend/uv.lock",
    "backend/new-runner/config.toml",
    "frontend/new-tool.config.mjs",
    "frontend/scripts/generate-api-types.mjs",
    ".github/workflows/ci.yml",
    "docs/plans/2026-09-28-jira-replacement/gate-cache.py",
    "docs/plans/2026-09-28-jira-replacement/select-gates.py",
])
def test_wide_or_unknown_verification_inputs_select_all_gates(path):
    gates, specs = _selected_gates(path)
    assert gates == set(ALL_GATES)
    assert specs == "ALL"


def test_docs_only_selection_stays_empty():
    gates, _ = _selected_gates("docs/design.md")
    assert gates == {"NONE"}


def test_frontend_source_selection_stays_focused():
    gates, specs = _selected_gates("frontend/src/pages/Projects.tsx")
    assert gates == FRONTEND_GATES
    assert specs == "ALL"


def test_staging_and_committing_unchanged_content_keeps_cache_key(content_repo):
    relative = "frontend/new-input.ts"
    (content_repo.repo / relative).write_text("export const value = 1;\n")
    _run_type_gate(content_repo)
    cache_files = _gate_cache_files(content_repo.repo)
    content_repo.git("add", "--", relative)
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert calls == []
    assert "REUSE  TYPE" in result.stdout
    content_repo.git("commit", "-q", "-m", "same content")
    result, calls = _run_type_gate(content_repo, reuse=True)
    assert calls == []
    assert "REUSE  TYPE" in result.stdout
    assert _gate_cache_files(content_repo.repo) == cache_files


def test_changed_since_lockfile_runs_affected_gates_end_to_end(content_repo):
    baseline = content_repo.git("rev-parse", "HEAD")
    (content_repo.repo / "frontend/package-lock.json").write_text("{}\n")
    result, calls = _run_in(content_repo, "--changed-since", baseline)
    assert result.returncode == 0, result.stdout + result.stderr
    for gate in FRONTEND_GATES | {"API"}:
        assert f"PASS  {gate}" in result.stdout
    assert "SKIP  BE (not selected)" in result.stdout
    assert ["npm", "run", "--silent", "typecheck"] in calls
    assert ["npm", "run", "--silent", "generate:api-types"] in calls


def test_changed_since_unknown_product_input_runs_all_gates(content_repo):
    baseline = content_repo.git("rev-parse", "HEAD")
    (content_repo.repo / "frontend/new-tool.config.mjs").write_text("export default {};\n")
    result, _ = _run_in(content_repo, "--changed-since", baseline)
    assert result.returncode == 0, result.stdout + result.stderr
    for gate in ALL_GATES:
        assert f"PASS  {gate}" in result.stdout
