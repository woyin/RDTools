#!/usr/bin/env bash
# Full gate run for the 2026-09-28 Jira replacement plan.
# Used by the implementing agent at every milestone end and by the acceptor.
#
# Usage: bash docs/plans/2026-09-28-jira-replacement/verify-all.sh
#        [--gates BE,TYPE,LINT] [--skip-e2e]
#        [--changed-since <ref>]
# Default: all gates. Selected gates and --skip-e2e are partial verification.
# --changed-since <ref> derives the gate list from the paths changed since
# <ref> (committed + working tree + untracked): backend-only changes skip the
# frontend gates, frontend-only changes skip BE/PG/MIG, and MIG/PG only run
# when migrations or models changed. E2E then runs only the specs that touch
# the changed API surface (all specs for wide changes). --gates overrides the
# derived gate list. Exit code is non-zero if any gate fails. PostgreSQL
# tests must actually run: a run where they are skipped counts as a failure.
# Gates that pass are recorded in eval-artifacts/gate-cache/content-<hash>.json
# (per-gate result, duration, log summary). The cache key is a digest over the
# contents of the product and test paths (backend/, frontend/, compose.yaml)
# plus the gate scripts themselves — tracked files at their working-tree state
# plus untracked files; docs/ and eval-artifacts/ are excluded. --reuse skips
# gates that already passed for the same content, regardless of commit id or
# whether the working tree is clean, so docs-only edits (committed or not)
# still reuse. --changed-since subsets and LIVE results are never reused.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SKIP_E2E=0
RUN_LIVE=0
REUSE=0
SELECTED_GATES=""
CHANGED_SINCE=""
E2E_SPEC_ARGS=""
RUN_STARTED=$SECONDS

usage() {
  echo "Usage: bash $0 [--gates BE,TYPE,LINT] [--skip-e2e] [--changed-since <ref>] [--reuse] [--live]"
  echo "Gates: BE,BE-COV,COMPILE,TYPE,LINT,EVAL,MIG,PG,API,FE-LINT,FE-TEST,FE-TYPE,FE-BUILD,E2E,LIVE"
  echo "Without --gates every gate runs; a selected run is not full verification."
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --gates)
      if [[ $# -lt 2 || -z "$2" ]]; then usage >&2; exit 2; fi
      SELECTED_GATES="$2"
      shift 2
      ;;
    --changed-since)
      if [[ $# -lt 2 || -z "$2" ]]; then usage >&2; exit 2; fi
      CHANGED_SINCE="$2"
      shift 2
      ;;
    --live) RUN_LIVE=1; shift ;;
    --reuse) REUSE=1; shift ;;
    --skip-e2e) SKIP_E2E=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -n "$CHANGED_SINCE" ]]; then
  if ! git -C "$ROOT" rev-parse --verify --quiet "${CHANGED_SINCE}^{commit}" >/dev/null; then
    echo "--changed-since: not a valid git ref: $CHANGED_SINCE" >&2; exit 2
  fi
fi

if [[ -n "$CHANGED_SINCE" && -z "$SELECTED_GATES" ]]; then
  # Committed changes since the ref + working tree changes + untracked files.
  CHANGED_FILES=()
  while IFS= read -r line; do CHANGED_FILES+=("$line"); done < <(
    { git -C "$ROOT" diff --name-only "${CHANGED_SINCE}" --;
      git -C "$ROOT" ls-files --others --exclude-standard; } | sort -u
  )
  if [[ ${#CHANGED_FILES[@]} -eq 0 ]]; then
    echo "--changed-since $CHANGED_SINCE: no changed files detected; running all gates"
  else
    selection="$(printf '%s\n' "${CHANGED_FILES[@]}" | python3 "$SCRIPT_DIR/select-gates.py" "$ROOT")"
    SELECTED_GATES="$(echo "$selection" | sed -n 1p)"
    E2E_SPEC_ARGS="$(echo "$selection" | sed -n 2p)"
    echo "Changed-path verification since $CHANGED_SINCE (${#CHANGED_FILES[@]} files)"
    echo "  gates: ${SELECTED_GATES:-none}"
    if [[ "$E2E_SPEC_ARGS" != "ALL" && -n "$E2E_SPEC_ARGS" ]]; then
      echo "  e2e specs: $E2E_SPEC_ARGS"
    fi
  fi
fi

if [[ -n "$SELECTED_GATES" ]]; then
  if [[ "$SELECTED_GATES" == ,* || "$SELECTED_GATES" == *, || "$SELECTED_GATES" == *,,* ]]; then
    echo "Invalid gate list: $SELECTED_GATES" >&2; exit 2
  fi
  IFS=',' read -r -a requested_gates <<< "$SELECTED_GATES"
  for requested in "${requested_gates[@]}"; do
    case "$requested" in
      NONE) ;;  # derived selection: no gate matches the changed paths
      BE|BE-COV|COMPILE|TYPE|LINT|EVAL|MIG|PG|API|FE-LINT|FE-TEST|FE-TYPE|FE-BUILD|E2E|LIVE) ;;
      *) echo "Unknown gate: $requested" >&2; usage >&2; exit 2 ;;
    esac
  done
fi

if [[ -n "$SELECTED_GATES" || $SKIP_E2E -eq 1 ]]; then
  echo "Partial verification: ${SELECTED_GATES:-all gates except E2E}"
else
  echo "Full verification: all gates"
fi

PG_CONTAINER=rdtools-test-pg
PG_PORT=56432
PG_URL="postgresql+asyncpg://rdtools:rdtools@127.0.0.1:${PG_PORT}/rdtools_test"

# --- Pass-result cache: eval-artifacts/gate-cache/content-<hash>.json.
# Content-addressed key: digest over the path set and the per-file worktree
# content hashes of the product/test paths (backend/, frontend/, compose.yaml)
# and the gate scripts. Tracked files are hashed at their working-tree state,
# so uncommitted edits change the key; untracked (non-ignored) files in those
# paths are included too; docs/ and eval-artifacts/ never enter the key.
# No commit id and no clean/dirty distinction: identical contents reuse.
# The ancestor-commit fallback this replaces was strictly weaker — a docs-only
# commit now has the same content key as its parent, and the commit-graph walk
# could neither see working-tree changes nor survive rebases. It is removed.
# VERIFY_GATE_CACHE_DIR relocates the cache (tests use a temp dir so runs
# never write the repo's eval-artifacts).
CACHE_DIR="${VERIFY_GATE_CACHE_DIR:-$ROOT/eval-artifacts/gate-cache}"
CACHE_LOOKUP_FILE=""
CACHE_RECORD_FILE=""
E2E_CACHE_SPECS="ALL"
if [[ -z "$E2E_SPEC_ARGS" || "$E2E_SPEC_ARGS" == "ALL" ]]; then
  E2E_CACHE_SPECS="ALL"
else
  E2E_CACHE_SPECS="$E2E_SPEC_ARGS"
fi
CACHE_KEY_TMP="$(mktemp)" || CACHE_KEY_TMP=""
CACHE_CONTENT_HASH=""
if [[ -n "$CACHE_KEY_TMP" ]] && git -C "$ROOT" ls-files --cached --others --exclude-standard -z -- \
      backend frontend compose.yaml \
      "$SCRIPT_DIR/verify-all.sh" "$SCRIPT_DIR/gate-cache.py" "$SCRIPT_DIR/select-gates.py" \
      > "$CACHE_KEY_TMP" 2>/dev/null; then
  # Digest of two NUL-separated parts: (1) the path set itself — added or
  # deleted files change it; (2) per-file content hashes of exactly those
  # worktree files — deleted tracked files fail to hash and drop out of this
  # part, which also changes the digest.
  CACHE_CONTENT_HASH="$(
    {
      cat "$CACHE_KEY_TMP"
      git -C "$ROOT" hash-object --stdin-paths --no-filters < "$CACHE_KEY_TMP" 2>/dev/null
    } | shasum -a 256 | cut -d' ' -f1
  )"
fi
rm -f "$CACHE_KEY_TMP"
if [[ -z "$CACHE_CONTENT_HASH" ]]; then
  # No usable content identity (gitless checkout, stubbed git failure):
  # keep caching off rather than writing meaningless files.
  REUSE=0
else
  CACHE_RECORD_FILE="$CACHE_DIR/content-${CACHE_CONTENT_HASH}.json"
  CACHE_LOOKUP_FILE="$CACHE_RECORD_FILE"
fi

declare -a RESULTS=()
FAILED=0

gate() {
  local name="$1"; shift
  if [[ -n "$SELECTED_GATES" ]]; then
    case ",$SELECTED_GATES," in
      *,"$name",*) ;;
      *) RESULTS+=("SKIP  $name (not selected)"); return 0 ;;
    esac
  fi
  if [[ "$name" == "E2E" && $SKIP_E2E -eq 1 ]]; then
    RESULTS+=("SKIP  E2E (--skip-e2e)"); return 0
  fi
  if [[ "$name" == "LIVE" && $RUN_LIVE -eq 0 && -z "$SELECTED_GATES" ]]; then
    RESULTS+=("SKIP  LIVE (opt-in; use --live or --gates LIVE)"); return 0
  fi
  if [[ $REUSE -eq 1 && "$name" != "LIVE" ]]; then
    local cached_specs_args=( )
    [[ "$name" == "E2E" ]] && cached_specs_args=(--specs "$E2E_CACHE_SPECS")
    local cached_secs
    if cached_secs="$(python3 "$SCRIPT_DIR/gate-cache.py" lookup "$CACHE_LOOKUP_FILE" "$name" ${cached_specs_args[@]+"${cached_specs_args[@]}"} 2>/dev/null)"; then
      echo "===== [$name] reused from gate-cache (${cached_secs}s)"
      RESULTS+=("REUSE  $name (reused from cache, ${cached_secs}s)")
      return 0
    fi
  fi
  local started=$SECONDS
  local log code
  log="$(mktemp)" || return 1
  echo
  echo "===== [$name] $*"
  "$@" 2>&1 | tee "$log"
  code=${PIPESTATUS[0]}
  if [[ $code -eq 0 ]]; then
    RESULTS+=("PASS  $name ($((SECONDS - started))s)")
    if [[ "$name" != "LIVE" && -n "$CACHE_RECORD_FILE" ]]; then
      [[ "$name" == "E2E" ]] && cache_specs_args=(--specs "$E2E_CACHE_SPECS")
      python3 "$SCRIPT_DIR/gate-cache.py" update "$CACHE_RECORD_FILE" "$name" \
        "$((SECONDS - started))" "$(tail -n 40 "$log")" ${cache_specs_args[@]+"${cache_specs_args[@]}"} || true
    fi
  else
    RESULTS+=("FAIL  $name ($((SECONDS - started))s)")
    FAILED=1
  fi
  rm -f "$log"
  return "$code"
}

ensure_postgres() {
  if ! docker inspect "$PG_CONTAINER" >/dev/null 2>&1; then
    # Parallel workers rebuild the schema per test on one instance: raise the
    # lock budget (default 64 exhausts under concurrent DDL) and connections.
    docker run -d --name "$PG_CONTAINER" \
      -e POSTGRES_USER=rdtools -e POSTGRES_PASSWORD=rdtools -e POSTGRES_DB=rdtools_test \
      -p "${PG_PORT}:5432" postgres:17-alpine \
      -c max_locks_per_transaction=256 -c max_connections=200 >/dev/null || return 1
  elif [[ "$(docker inspect -f '{{.State.Running}}' "$PG_CONTAINER")" != "true" ]]; then
    docker start "$PG_CONTAINER" >/dev/null || return 1
  fi
  for _ in $(seq 1 30); do
    docker exec "$PG_CONTAINER" pg_isready -U rdtools -d rdtools_test >/dev/null 2>&1 && return 0
    sleep 1
  done
  echo "PostgreSQL did not become ready"; return 1
}

# Mirrors CI: the default suite runs without a PostgreSQL URL.
backend_tests()    { (cd "$ROOT/backend" && env -u RDTOOLS_TEST_POSTGRES_URL uv run --extra dev pytest -q --durations=30); }
backend_coverage() {
  (cd "$ROOT/backend" && env -u RDTOOLS_TEST_POSTGRES_URL uv run --extra dev pytest -q \
    --cov=app.work_items.status --cov=app.work_items.intake \
    --cov=app.work_items.operations --cov=app.work_items.queries \
    --cov-branch --cov-fail-under=90 \
    tests/test_work_item_status_use_case.py tests/test_work_items_api.py \
    tests/test_work_item_intake.py tests/test_work_item_queries.py \
    tests/test_bulk_edit.py tests/test_dependency_governance.py \
    tests/test_custom_workflow_statuses.py \
    tests/test_work_item_entrypoint_contract.py tests/test_work_items_extra.py)
}
backend_compile()  { (cd "$ROOT/backend" && uv run python -m compileall -q app); }
backend_types()    { (cd "$ROOT/backend" && uv run pyright app scripts evals); }
backend_lint()     { (cd "$ROOT/backend" && uv run ruff check app scripts evals); }
feature_evaluation_stub() { (cd "$ROOT/backend" && uv run --frozen python -m evals.features.runner --mode stub); }
migrations() {
  local dir; dir="$(mktemp -d)" || return 1
  local code=0
  (cd "$ROOT/backend" && \
    RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$dir/rdtools.db" uv run --extra dev alembic upgrade head && \
    RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$dir/rdtools.db" uv run --extra dev alembic check && \
    RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$dir/rdtools.db" uv run --extra dev alembic downgrade -1 && \
    RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$dir/rdtools.db" uv run --extra dev alembic upgrade head) || code=$?
  rm -rf "$dir"
  return "$code"
}
postgres_tests() {
  ensure_postgres || return 1
  local log code
  log="$(mktemp)" || return 1
  (cd "$ROOT/backend" && RDTOOLS_TEST_POSTGRES_URL="$PG_URL" uv run --frozen --extra dev python -m pytest -q -rs --durations=30 tests/postgres 2>&1) | tee "$log"
  code=${PIPESTATUS[0]}
  if [[ $code -eq 0 ]] && grep -Eq '[0-9]+ skipped' "$log"; then
    echo "PostgreSQL tests were skipped; this counts as a failure"
    code=1
  fi
  rm -f "$log"
  return "$code"
}
api_types_drift() {
  local generated="$ROOT/frontend/src/api/generated/schema.d.ts"
  local snapshot_dir snapshot status=0
  snapshot_dir="$(mktemp -d)" || return 1
  snapshot="$snapshot_dir/schema.d.ts"
  cp "$generated" "$snapshot" || { rm -rf "$snapshot_dir"; return 1; }

  if ! (cd "$ROOT/frontend" && npm run --silent generate:api-types >/dev/null); then
    status=1
  elif ! cmp -s "$snapshot" "$generated"; then
    diff -u "$snapshot" "$generated" || true
    echo "Generated API types differ from the checked-in schema" >&2
    status=1
  fi

  # The gate is a read-only drift check. Preserve staged and unstaged changes
  # even when generation finds a stale schema or fails partway through.
  cp "$snapshot" "$generated" || status=1
  rm -rf "$snapshot_dir"
  return "$status"
}
frontend_lint()    { (cd "$ROOT/frontend" && npm run --silent lint); }
frontend_tests()   { (cd "$ROOT/frontend" && npm test --silent); }
frontend_types()   { (cd "$ROOT/frontend" && npm run --silent typecheck); }
frontend_build()   { (cd "$ROOT/frontend" && npm run --silent build >/dev/null); }
e2e() {
  if [[ -n "$E2E_SPEC_ARGS" && "$E2E_SPEC_ARGS" != "ALL" ]]; then
    local -a spec_args
    read -r -a spec_args <<< "$E2E_SPEC_ARGS"
    echo "Running E2E subset: ${spec_args[*]}"
    (cd "$ROOT/frontend" && npm run --silent test:e2e -- "${spec_args[@]}")
  else
    (cd "$ROOT/frontend" && npm run --silent test:e2e)
  fi
}

live_smoke() { (cd "$ROOT/backend" && uv run python -m evals.smoke.ai_smoke); }

gate "BE"        backend_tests
gate "BE-COV"    backend_coverage
gate "COMPILE"   backend_compile
gate "TYPE"      backend_types
gate "LINT"      backend_lint
gate "EVAL"      feature_evaluation_stub
gate "MIG"       migrations
gate "PG"        postgres_tests
gate "API"       api_types_drift
gate "FE-LINT"   frontend_lint
gate "FE-TEST"   frontend_tests
gate "FE-TYPE"   frontend_types
gate "FE-BUILD"  frontend_build
gate "E2E" e2e
gate "LIVE" live_smoke

echo
echo "===== Summary"
printf '%s\n' "${RESULTS[@]}"
echo "Gate cache: $CACHE_RECORD_FILE"
echo "Elapsed: $((SECONDS - RUN_STARTED))s"
exit $FAILED
