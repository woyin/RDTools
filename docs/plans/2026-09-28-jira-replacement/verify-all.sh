#!/usr/bin/env bash
# Current Go + Node development gates. The historical Python/cache selector is retired.
# Image, isolated compose and live-provider acceptance remain separate release checks.
set -euo pipefail

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
  echo "Usage: bash $0"
  echo 'Requires RDTOOLS_TEST_DATABASE_URL and RDTOOLS_TEST_REDIS_URL.'
  echo 'Runs Go build/vet/PG+Redis tests, all route contracts, frontend generation/gates/build and Chromium E2E.'
  echo 'Historical --gates/--reuse/--changed-since/--skip-e2e/--live options are retired.'
  exit 0
fi
if [[ $# -ne 0 ]]; then
  echo 'Historical selective/cache gate options are retired; use the current CI workflow or run this entrypoint without options.' >&2
  exit 2
fi
: "${RDTOOLS_TEST_DATABASE_URL:?Set an isolated PostgreSQL test database URL}"
: "${RDTOOLS_TEST_REDIS_URL:?Set an isolated Redis test URL}"
RDTOOLS_GATE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
RDTOOLS_GATE_ROUTES="$(mktemp /tmp/rdtools-go-routes.XXXXXX)"
trap 'rm -f "$RDTOOLS_GATE_ROUTES"' EXIT
(
  cd "$RDTOOLS_GATE_ROOT/backend-go"
  go build ./...
  go vet ./...
  go run ./cmd/codecheck
  go test -count=1 ./...
  RDTOOLS_ROUTE_INVENTORY_OUTPUT="$RDTOOLS_GATE_ROUTES" go test ./internal/api -run '^TestRouteDispatchInventory$' -count=1
)
node -e 'const routes=JSON.parse(require("fs").readFileSync(process.argv[1],"utf8")); const missing=routes.filter(r=>r.state==="missing"); if(!routes.length||missing.length){console.error(missing);process.exit(1)}' "$RDTOOLS_GATE_ROUTES"
(
  cd "$RDTOOLS_GATE_ROOT/frontend"
  npm run generate:api-types
  npm run typecheck
  npm run lint
  npm run test
  npm run build
  E2E_DATABASE_URL="${E2E_DATABASE_URL:-$RDTOOLS_TEST_DATABASE_URL}" npm run test:e2e
)
