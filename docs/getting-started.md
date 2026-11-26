# RDTools 快速开始

更新日期：2026-11-20。本地开发与生产部署均使用 **Go 后端 + React/Vite 前端 + PostgreSQL**（可选 Redis 事件提示），不再依赖 Python 或 SQLite。文档入口与交付边界见 [docs/README.md](README.md)。

## 准备环境

- Go 1.26+（见 `backend-go/go.mod`）
- PostgreSQL 17（或兼容版本；Go 迁移工具从零建立全部 88 个历史修订）
- Node.js 24+ 与 npm
- 可选：Redis 7（仅作事件流提示；不可用时自动退回数据库轮询）

主要目录为 `backend-go/`（API、MCP、worker、scheduler、迁移与管理员 CLI）、`frontend/`（React 19 + Vite）、`scripts/`（Node 运维校验脚本）与 `docs/`。完整检查与生产操作见 [仓库 README](../README.md)。

## 启动本地服务

1. 准备本地 PostgreSQL 数据库并配置环境变量（`backend-go` 默认监听 `:8082`，若配合 Vite 默认 `/api` 代理 `:8000`，建议显式设置 `RDTOOLS_LISTEN_ADDR=:8000`）：

```bash
export RDTOOLS_DATABASE__URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools?sslmode=disable'
export RDTOOLS_AUTH__JWT_SECRET='dev-only-change-me'
export RDTOOLS_LISTEN_ADDR=':8000'
```

2. 运行 Go 迁移工具并创建管理员：

```bash
cd backend-go
go run ./cmd/migrate up --schema public --target head
go run ./cmd/admin create-admin --username admin --email admin@example.com
go run ./cmd/server api
```

如需本地验证后台定时与异步执行，可另开终端运行：

```bash
cd backend-go
go run ./cmd/server worker --drain-timeout 30
go run ./cmd/server scheduler --poll-seconds 60 --catch-up-days 3
go run ./cmd/mcp --transport http
```

3. 另开终端启动前端开发服务器：

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 **3000**（见 `frontend/vite.config.js`），将 `/api` 转发到 `http://localhost:${E2E_BACKEND_PORT:-8000}`。若后端保留默认 `:8082`，前端启动时设置 `E2E_BACKEND_PORT=8082 npm run dev`。

## 配置 AI Provider

Go 服务直接从进程环境变量读取配置，不会隐式加载根 `.env`：

- OpenAI 兼容端点：设置 `RDTOOLS_AI__DEFAULT_PROVIDER=openai`，以及 `RDTOOLS_AI__OPENAI__API_BASE`、`RDTOOLS_AI__OPENAI__API_KEY`、`RDTOOLS_AI__OPENAI__MODEL`（也兼容 `RDTOOLS_AI__PROVIDERS__OPENAI__*`；同一前缀下 `PROVIDERS` 优先）。
- Compose 部署时，根目录 `compose.yaml` 会读取 `.env` 中的 `CPA_BASE_URL`、`CPA_API_KEY`、`CPA_MODELS` 并映射到 `RDTOOLS_AI__OPENAI__*`。
- 其他原生提供商支持 `anthropic`、`google` 与 `local`（默认 `http://localhost:11434/v1`）。
- 生产环境（`RDTOOLS_APP__ENVIRONMENT=production`）严格禁止启用 `RDTOOLS_AI_STUB_RESPONSES=1` / `RDTOOLS_AI__STUB_RESPONSES=1`。

未配置 AI 模型时，`/api/v1/ai/status` 返回 `configured: false`，受控 AI 生成端点返回 `503 ai_not_configured`，其余项目管理能力正常使用。未配置语义检索时 `embedding.mode` 固定为 `keyword`。邮件通知需另外配置 `RDTOOLS_EMAIL__SMTP_HOST` 与 `RDTOOLS_EMAIL__SMTP_FROM`。

## 数据库与生产

迁移文件内嵌在 `backend-go/internal/migrate/`，按历史版本号管理并保留有数据拒降护栏。升级前请先备份业务数据库，禁止通过清空数据绕过护栏。

生产 Compose 部署（7 个服务：`postgres`、`redis`、`migrate`、`backend`、`worker`、`scheduler`、`mcp`）及配置项详见 [部署配置](deployment.md)。

## 开始使用

创建项目后，在 `/work-items` 创建或审阅事项，通过 `/browse/{项目编号}` 打开详情。看板与 Backlog 位于 `/projects/{项目key}/board` 与 `/projects/{项目key}/backlog`；嵌入式 OpenAPI 文档位于 `/docs`、`/redoc` 与 `/openapi.json`。完整功能说明见 [用户指南](user-guide.md)。
