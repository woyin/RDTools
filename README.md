# RDTools

Go (`backend-go/`) + React/TypeScript (`frontend/`) + PostgreSQL 17 R&D project management platform.

## Verify

```bash
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```
