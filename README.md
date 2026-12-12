# RDTools

Go (`backend-go/`) + React/TypeScript (`frontend/`) + PostgreSQL 17 R&D project management platform.

## Verify

```bash
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```

## Pipeline

Every pull request runs `CI`: Go build, vet and static gates, five PostgreSQL-backed Go test shards, frontend gates, the delivery image booted as a stack with the root `compose.yaml`, and three browser E2E shards. A merge to `master` publishes `ghcr.io/woyin/rdtools` only after CI passes and the image passes the compose acceptance journey. Comment `/merge` on a pull request to merge it once every check has passed; production rollout and the merge guards are described in [deploy/README.md](deploy/README.md).
