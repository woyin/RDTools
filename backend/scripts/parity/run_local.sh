#!/usr/bin/env bash
# Rebuild the parity environment from scratch and diff the Go candidate against
# the Python reference. CI-only: the shipped service never runs this.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
BACKEND="$ROOT/backend"
GO="$ROOT/backend-go"
PG_CONTAINER=rdtools-parity-pg
PG_PORT=55433
DB_URL="postgresql+asyncpg://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity"
JWT_SECRET=parity-secret
PY_PORT=18081
GO_PORT=18082
GO_BIN="${TMPDIR:-/tmp}/rdtools-parity-server"

cleanup() {
  for pid in "${PY_PID:-}" "${GO_PID:-}"; do
    [[ -n "${pid}" ]] && kill "${pid}" 2>/dev/null || true
  done
  for pid in "${PY_PID:-}" "${GO_PID:-}"; do
    [[ -n "${pid}" ]] && wait "${pid}" 2>/dev/null || true
  done
  docker rm -f "${PG_CONTAINER}" >/dev/null 2>&1 || true
  rm -f "${GO_BIN}"
}
trap cleanup EXIT

for port in "${PY_PORT}" "${GO_PORT}"; do
  if lsof -nP -iTCP:"${port}" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "port ${port} is already in use; stop the stale process first" >&2
    exit 1
  fi
done

docker rm -f "${PG_CONTAINER}" >/dev/null 2>&1 || true
docker run -d --name "${PG_CONTAINER}" \
  -e POSTGRES_DB=rdtools_parity -e POSTGRES_USER=rdtools -e POSTGRES_PASSWORD=parity \
  -p "${PG_PORT}:5432" postgres:17-alpine >/dev/null
for _ in $(seq 1 30); do
  docker exec "${PG_CONTAINER}" pg_isready -U rdtools -d rdtools_parity >/dev/null 2>&1 && break
  sleep 1
done

(
  cd "${BACKEND}"
  RDTOOLS_DATABASE__URL="${DB_URL}" RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET="${JWT_SECRET}" \
    .venv/bin/python -m alembic upgrade head >/dev/null
  RDTOOLS_DATABASE__URL="${DB_URL}" RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET="${JWT_SECRET}" \
    .venv/bin/python scripts/parity/seed.py
)

BUILD_COMMIT="$(git -C "${ROOT}" rev-parse HEAD)"

(
  cd "${BACKEND}"
  exec env RDTOOLS_DATABASE__URL="${DB_URL}" RDTOOLS_DOTENV_DISABLED=1 \
    RDTOOLS_DISABLE_RATE_LIMITING=1 \
    RDTOOLS_AUTH__JWT_SECRET="${JWT_SECRET}" RDTOOLS_APP__SECRET_KEY=parity-app \
    RDTOOLS_BUILD_COMMIT="${BUILD_COMMIT}" \
    .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PY_PORT}"
) >/tmp/parity-python.log 2>&1 &
PY_PID=$!

(
  cd "${GO}"
  go build -o "${GO_BIN}" ./cmd/server
  exec env RDTOOLS_DATABASE__URL="${DB_URL}" RDTOOLS_AUTH__JWT_SECRET="${JWT_SECRET}" \
    RDTOOLS_BUILD_COMMIT="${BUILD_COMMIT}" RDTOOLS_LISTEN_ADDR="127.0.0.1:${GO_PORT}" "${GO_BIN}"
) >/tmp/parity-go.log 2>&1 &
GO_PID=$!

for _ in $(seq 1 60); do
  if curl -fsS "http://127.0.0.1:${PY_PORT}/healthz" >/dev/null 2>&1 \
     && curl -fsS "http://127.0.0.1:${GO_PORT}/healthz" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if ! curl -fsS "http://127.0.0.1:${PY_PORT}/healthz" >/dev/null 2>&1 \
   || ! curl -fsS "http://127.0.0.1:${GO_PORT}/healthz" >/dev/null 2>&1; then
  echo "a server failed to start" >&2
  tail -20 /tmp/parity-python.log /tmp/parity-go.log >&2 || true
  exit 1
fi

cd "${BACKEND}"
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --corpus scripts/parity/corpus/auth.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/workitems_write.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/components.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/search.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/filters.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/permissions.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/kanban.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/sprints.json
# AI workflow corpora (S11 round): after sprints, before S8 accounts. The five
# files below seed their own rows with reset_sql and read them back, so they do
# not depend on seed.py changes.
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/ai_drafts.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/ai_feedback.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/work_item_export.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/acceptance_evidence.json
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/schedule_apply.json
# S8 runs last: it creates users and bumps auth epochs, which no earlier corpus
# should see.
.venv/bin/python scripts/parity/run_parity.py \
  --python-url "http://127.0.0.1:${PY_PORT}" \
  --go-url "http://127.0.0.1:${GO_PORT}" \
  --database-url "postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  --corpus scripts/parity/corpus/accounts.json
# The store test needs live fixtures, so it runs against the same database
# after the last corpus restored the seed state.
(cd "${GO}" && RDTOOLS_TEST_DATABASE_URL="postgresql://rdtools:parity@127.0.0.1:${PG_PORT}/rdtools_parity" \
  go test ./internal/store -run 'TestMoveCardRollsBack|TestSprintFixtures' -count=1)
