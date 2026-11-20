#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
CONTAINER=rdtools-fullgo-wave1-pg
PY_PID=
GO_PID=
BUILD_DIR=$(mktemp -d /tmp/rdtools-wave1-build.XXXXXX)
cleanup() {
 for p in "$PY_PID" "$GO_PID"; do if [[ -n "$p" ]]; then kill "$p" 2>/dev/null || true; fi; done
 docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
 rm -rf -- "$BUILD_DIR"
}
docker run -d --name "$CONTAINER" -e POSTGRES_DB=fullgo_wave1 -e POSTGRES_USER=rdtools -e POSTGRES_PASSWORD=wave1 -p 55440:5432 postgres:17-alpine >/dev/null
trap cleanup EXIT
for i in $(seq 1 30); do if docker exec "$CONTAINER" pg_isready -U rdtools -d fullgo_wave1 >/dev/null 2>&1; then break; fi; sleep 1; done
export RDTOOLS_DATABASE__URL=postgresql+asyncpg://rdtools:wave1@127.0.0.1:55440/fullgo_wave1
export RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_AUTH__JWT_SECRET=parity-secret RDTOOLS_DISABLE_RATE_LIMITING=1 RDTOOLS_APP__SECRET_KEY=parity-app
cd "$ROOT/backend"
.venv/bin/python -m alembic upgrade head >/tmp/full-go-wave1-migrate.log 2>&1
.venv/bin/python scripts/parity/seed.py >/tmp/full-go-wave1-seed.log 2>&1
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 18091 >/tmp/full-go-wave1-python.log 2>&1 &
PY_PID=$!
cp -R "$ROOT/backend-go/." "$BUILD_DIR/"
cd "$BUILD_DIR"
go build -o /tmp/full-go-wave1-server ./cmd/server
RDTOOLS_LISTEN_ADDR=127.0.0.1:18092 /tmp/full-go-wave1-server >/tmp/full-go-wave1-go.log 2>&1 &
GO_PID=$!
for i in $(seq 1 40); do if curl -fsS http://127.0.0.1:18091/healthz >/dev/null 2>&1 && curl -fsS http://127.0.0.1:18092/healthz >/dev/null 2>&1; then break; fi; sleep 1; done
cd "$ROOT/backend"
.venv/bin/python scripts/parity/run_parity.py --python-url http://127.0.0.1:18091 --go-url http://127.0.0.1:18092 --database-url postgresql://rdtools:wave1@127.0.0.1:55440/fullgo_wave1 --corpus "${1:-scripts/parity/corpus/full_go_wave1.json}"
