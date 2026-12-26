# RDTools

Go (`backend-go/`) + React/TypeScript (`frontend/`) + PostgreSQL 17 R&D project management platform.

## Layout

- `backend-go/`: Go services, PostgreSQL migrations and their tests.
- `frontend/`: the React application, its unit tests and the browser suite.
- `deploy/`: the compose deployment and its runbook.
- `docs/`: design notes and operations documents.
- `.github/`: the CI, publishing, deployment and merge guard workflows.

## 事项流转

[规格、完成定义和看板容量限制](docs/transition-governance.md)说明项目如何启用门禁、处理流转失败和验证配置。

[编码简报与治理观测](docs/coding-governance.md)说明如何核对交付证据、比较 AI 辅助样本、定位积压并配置站内提醒。

## Verify

```bash
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```

`go test ./...` needs `RDTOOLS_TEST_DATABASE_URL` and `RDTOOLS_TEST_REDIS_URL`. The tests that need PostgreSQL
or Redis skip themselves without them, so a guard test fails the run and names the missing variables;
`go test -short ./...` is the static-only run.

## Pipeline

Every pull request runs `CI`: Go build, vet and static gates, five PostgreSQL-backed Go test shards, frontend gates, the delivery image booted as a stack with the root `compose.yaml`, and three browser E2E shards. A merge to `master` publishes `ghcr.io/woyin/rdtools-oss` only after CI passes and the image passes the compose acceptance journey. Comment `/merge` on a pull request to merge it once every check has passed; production rollout and the merge guards are described in [deploy/README.md](deploy/README.md); every workflow is mapped in [docs/ci.md](docs/ci.md).

## License

RDTools is released under the [MIT License](LICENSE). Copyright (c) 2026 woyin.

Third-party dependencies stay under their own licenses; the dependency lists are
`backend-go/go.mod` and `frontend/package.json`. Contribution rules are in
[CONTRIBUTING.md](CONTRIBUTING.md); set your Git author email to a GitHub noreply
address such as `ID+woyin@users.noreply.github.com` so no personal email is
published in commit history; security reports follow [SECURITY.md](SECURITY.md).

