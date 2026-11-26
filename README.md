# RDTools

RDTools 面向研发团队，提供日常传统项目与敏捷管理能力，覆盖工时、人员分配、依赖、看板、迭代、缺陷、报表、自定义工作流、MCP 工具面，以及需求完善、拆分与可控 AI 工作流（不迁移 JIRA 数据）。

当前项目已全面运行于 **Go + TypeScript/React + PostgreSQL**：默认镜像、Compose、数据库迁移、后台执行、MCP 服务、CI/CD 与浏览器 E2E 均脱离 Python 运行（详见 [全量 Go 迁移验收](docs/plans/2026-11-18-full-go/final-acceptance.md)）。

- 前端：React 19 + TypeScript + Vite
- 后端：Go 1.26（`net/http` + `pgx/v5`，单容器内置 API / worker / scheduler / MCP / migrate / admin）
- 数据库：PostgreSQL 17（由 `backend-go/cmd/migrate` 原生维护 88 个历史版本，head `20261120_0041`）；可选 Redis 7 事件提示

架构、领域术语与全部文档索引见 [架构文档](docs/architecture.md)、[项目上下文](CONTEXT.md)、[ADR](docs/adr) 与 [docs/README.md](docs/README.md)。

## 快速开始（本地开发）

要求：Go 1.26+、PostgreSQL 17、Node.js 24+ 与 npm（可选 Redis 7）。完整操作说明见 [快速开始](docs/getting-started.md)。

```bash
# 1. 初始化环境变量并执行 Go 数据库迁移与管理员引导
export RDTOOLS_DATABASE__URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools?sslmode=disable'
export RDTOOLS_AUTH__JWT_SECRET='dev-only-change-me'
export RDTOOLS_LISTEN_ADDR=':8000'

cd backend-go
go run ./cmd/migrate up --schema public --target head
go run ./cmd/admin create-admin --username admin --email admin@example.com
go run ./cmd/server api
```

另开终端启动前端开发服务器（默认监听 `:3000`，代理 `/api` 到 `:8000`）：

```bash
cd frontend
npm ci
npm run dev
```

按需启动后台执行器、定时调度器或独立 MCP 服务：

```bash
cd backend-go
go run ./cmd/server worker --drain-timeout 30
go run ./cmd/server scheduler --poll-seconds 60 --catch-up-days 3
go run ./cmd/mcp --transport http
```

## 验证命令

在提交前执行与 CI 一致的 Go 与前端检查（数据库集成测试需将 `RDTOOLS_TEST_DATABASE_URL` 指向隔离测试库，每个测试自建并清理独立 schema）：

```bash
# Backend (Go)
cd backend-go
go build ./...
go vet ./...
go run ./cmd/codecheck   # 强制检查非迁移 Go 包的圈复杂度 <= 25 与 GoDoc 注释覆盖
RDTOOLS_TEST_DATABASE_URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools_test?sslmode=disable' \
  RDTOOLS_TEST_REDIS_URL='redis://127.0.0.1:6379/0' \
  go test -count=1 ./...
```

```bash
# Frontend (Node / Vitest / Chromium E2E)
cd frontend
npm run generate:api-types   # 从 backend-go/internal/api/openapi.json 生成，不依赖 Python
npm run typecheck
npm run lint
npm run test
npm run build
E2E_DATABASE_URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools_test?sslmode=disable' npm run test:e2e
```

也可直接运行整合门禁脚本一次性执行以上检查及 537/537 路由契约门禁：

```bash
RDTOOLS_TEST_DATABASE_URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools_test?sslmode=disable' \
RDTOOLS_TEST_REDIS_URL='redis://127.0.0.1:6379/0' \
bash docs/plans/2026-09-28-jira-replacement/verify-all.sh
```

## 数据库迁移

迁移源码与 SQL 位于 `backend-go/internal/migrate/`，当前唯一 head 为 `20261120_0041`（共 88 个版本，详见 [迁移工具说明](backend-go/internal/migrate/README.md)）。

```bash
cd backend-go
RDTOOLS_DATABASE__URL='postgres://...' go run ./cmd/migrate status --schema public
RDTOOLS_DATABASE__URL='postgres://...' go run ./cmd/migrate up --schema public --target head
```

迁移通过数据库 session advisory lock 与有数据拒降护栏保护。生产升级前请先备份数据库，并在隔离副本上验证。

## 生产部署

要求：Docker Engine 与 Compose plugin。仓库根目录提供 `Dockerfile` 与 `compose.yaml`，包含 `postgres`、`redis`、`migrate`、`backend`、`worker`、`scheduler`、`mcp` 七个服务；API 同时托管构建好的前端静态资源、`/openapi.json`、`/docs` 与 `/redoc`。

```bash
cp .env.example .env
# 编辑 .env，设置 POSTGRES_PASSWORD、RDTOOLS_JWT_SECRET（均用 openssl rand -hex 32 生成）及可选 AI 配置
RDTOOLS_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
docker compose ps
docker compose exec backend rdtools-server readiness
curl --fail http://127.0.0.1:8080/healthz

# 仅首次部署：交互式创建系统管理员（密码经标准输入或终端读取，不进命令行参数）
docker compose exec backend rdtools-admin create-admin \
  --username admin --email admin@example.com
```

完整容器验证脚本见 `docs/ops/full-go/verify-compose.mjs` 与 `docs/ops/full-go/verify-live-ai.mjs`。面向互联网部署时，请在受信任的反向代理终止 TLS，并定期备份 `postgres-data`、`uploads` 与 `workspaces` 卷。详见 [部署配置](docs/deployment.md)。

## 运维

```bash
# 查看日志
docker compose logs -f --tail=200 migrate backend worker scheduler mcp postgres

# 数据库备份与恢复
docker compose exec -T postgres pg_dump -U rdtools -d rdtools --format=custom --no-owner --no-acl > rdtools.dump
docker compose exec -T postgres pg_restore -U rdtools -d rdtools --exit-on-error --no-owner --no-acl < rdtools.dump

# 升级镜像并自动运行 migrate
docker compose build --pull
docker compose up -d
```

不要提交 `.env`、数据库备份、上传文件、OAuth 凭据或 AI API 密钥。
