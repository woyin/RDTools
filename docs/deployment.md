# RDTools 部署与配置指南

更新日期：2026-11-20。本文档面向运维管理员，说明当前 **纯 Go 单镜像 + Docker Compose + PostgreSQL** 部署方式、环境变量配置与常见问题排查。

---

## 1. 生产环境部署方案

### 1.1 Docker Compose 部署（推荐）

仓库根目录提供 `Dockerfile` 与 `compose.yaml`，包含七个服务。前端构建产物打包在同一个纯 Go 镜像的 `/app/static` 中，镜像内内置 `rdtools-server`、`rdtools-migrate`、`rdtools-admin`、`rdtools-mcp` 四个静态二进制，**不包含 Python 运行时**。

| 服务 | 说明 |
|------|------|
| `postgres` | PostgreSQL 17，数据存于 `postgres-data` 卷 |
| `redis` | Redis 7，仅作事件流提示；持久事件真源仍在 PostgreSQL |
| `migrate` | 一次性初始化服务（`rdtools-migrate up --schema public --target head`），完成 88 个历史版本迁移后退出 |
| `backend` | `rdtools-server api`，提供 HTTP API、嵌入式 `/openapi.json`/`/docs`/`/redoc`、`/metrics`、`/mcp` 与前端静态托管；容器内监听 `:8000`，宿主机映射 `${RDTOOLS_PORT:-8080}:8000` |
| `worker` | `rdtools-server worker --drain-timeout 30`，消费维护任务、AI 自动化、报告草稿与 Agent/编码运行 |
| `scheduler` | `rdtools-server scheduler --poll-seconds 60 --catch-up-days 3`，写入定时意图并驱动集成投递循环与 TTL 清理 |
| `mcp` | `rdtools-mcp --transport http`，独立 HTTP/SSE MCP 服务进程（容器内监听 `0.0.0.0:8081`） |

#### 步骤 1：准备 `.env`

```bash
cp .env.example .env
```

编辑 `.env`，设置以下必填密钥（缺一不可，compose 启动时会校验）：

```bash
openssl rand -hex 32   # 分别生成 POSTGRES_PASSWORD 与 RDTOOLS_JWT_SECRET
```

其他常用环境变量（见根 `compose.yaml`）：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_PORT` | `8080` | 宿主机监听端口或 `[host_ip:]port`，映射到容器 `:8000` |
| `RDTOOLS_IMAGE` / `RDTOOLS_IMAGE_TAG` | `ghcr.io/woyin/rdtools:latest` | 预构建镜像与标签 |
| `RDTOOLS_BUILD_COMMIT` | `unknown` | 注入镜像并由 `/health/version` 返回的构建版本 |
| `CPA_BASE_URL` / `CPA_API_KEY` / `CPA_MODELS` | — | 可选：Compose 自动将其回退映射为 `RDTOOLS_AI__OPENAI__*` |

#### 步骤 2：构建并启动

```bash
RDTOOLS_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
docker compose ps
docker compose exec backend rdtools-server readiness
curl --fail http://127.0.0.1:8080/healthz
```

健康检查端点（由 `backend` 提供）：

- `GET /healthz` — 纯文本探针
- `GET /health/readiness` — 数据库连通性探针（`rdtools-server readiness` CLI 封装此请求）
- `GET /health/version` — 构建提交标识
- `GET /metrics` — Prometheus 指标

#### 使用 CI 构建的镜像（可选）

推送 `master`、`main` 或 `v*` 标签时，`.github/workflows/container-images.yml` 构建并推送单镜像 `ghcr.io/woyin/rdtools`（含 Zero-Python 校验）。默认构建 `linux/amd64`，可在 Actions 手动触发多架构构建。

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-user> --password-stdin
export RDTOOLS_IMAGE_TAG=sha-1234abcd
docker compose pull
docker compose up -d --no-build
```

#### 步骤 3：创建首个管理员

生产模式（`RDTOOLS_APP__ENVIRONMENT=production`）在根 `compose.yaml` 中关闭公开注册（`RDTOOLS_AUTH__ALLOW_REGISTRATION=false`）且禁止开启 AI stub。

使用容器内 `rdtools-admin` 引导首个管理员（密码通过终端或标准输入读取，不进命令行参数）：

```bash
docker compose exec backend rdtools-admin create-admin \
  --username admin --email admin@example.com
```

#### 步骤 4：配置 AI Provider（可选）

可将 OpenAI 兼容配置写入 `.env` 的 `CPA_BASE_URL`、`CPA_API_KEY` 与单个模型 ID `CPA_MODELS`，或在部署环境中直接设置规范变量 `RDTOOLS_AI__PROVIDERS__OPENAI__*` / `RDTOOLS_AI__OPENAI__*`（`PROVIDERS` 前缀优先于旧简写，Compose 会将 `CPA_*` 映射为 `RDTOOLS_AI__OPENAI__*`）。修改后重启应用服务生效：

```bash
docker compose up -d backend worker mcp
```

未配置 AI 模型时，受控 AI 生成端点明确返回 `503 ai_not_configured`，其余项目管理能力正常工作。

#### 反向代理与 TLS

面向团队或公网部署时，请在可信反向代理（如 Caddy / Nginx / 云负载均衡）终止 HTTPS 并转发请求至 `127.0.0.1:${RDTOOLS_PORT:-8080}`。如需限制监听来源，把 `.env` 中的 `RDTOOLS_PORT` 设为 `127.0.0.1:8080`。

---

### 1.2 裸机 / 本地直接运行

```bash
export RDTOOLS_DATABASE__URL='postgres://rdtools:rdtools@127.0.0.1:5432/rdtools?sslmode=disable'
export RDTOOLS_AUTH__JWT_SECRET='replace-with-random-secret'
export RDTOOLS_LISTEN_ADDR=':8000'

cd backend-go
go run ./cmd/migrate up --schema public --target head
go run ./cmd/admin create-admin --username admin --email admin@example.com
go run ./cmd/server api
```

后台进程可分别启动 `go run ./cmd/server worker`、`go run ./cmd/server scheduler` 与 `go run ./cmd/mcp --transport http`。

---

## 2. 环境变量配置详解

Go 后端通过环境变量读取所有配置（定义见 `backend-go/internal/config/`），不再读取 `backend/config.yaml`。嵌套层级用双下划线 `__` 分隔，布尔值支持 `1/true/yes/on` 与 `0/false/no/off`（非法值将拒绝启动）。

### 2.1 应用与监听

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_APP__ENVIRONMENT` | `development` | 运行环境；设为 `production` 时强制拒绝开启 AI stub |
| `RDTOOLS_APP__VERSION` | `0.1.0` | 应用版本字符串 |
| `RDTOOLS_LISTEN_ADDR` | `:8082`（镜像中为 `:8000`） | HTTP 服务监听地址 |
| `RDTOOLS_BUILD_COMMIT` | `unknown` | `/health/version` 返回的构建版本 |
| `RDTOOLS_OBSERVABILITY__METRICS_ENABLED` | `true` | 是否暴露 `/metrics` |
| `RDTOOLS_OBSERVABILITY__HEALTH_CHECK_DB` | `true` | `/health/readiness` 是否检查 PostgreSQL 连通性 |

### 2.2 数据库与事件提示

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_DATABASE__URL` | **必填** | PostgreSQL 连接串（兼容 `postgres://`、`postgresql://` 与历史 `postgresql+asyncpg://`） |
| `RDTOOLS_EVENTS__REDIS_URL` | `""` | 可选 Redis 地址（如 `redis://redis:6379/0`）；未配置或不可用时退回数据库轮询 |

### 2.3 认证与 OAuth

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_AUTH__JWT_SECRET` | **必填** | JWT 签名密钥 |
| `RDTOOLS_AUTH__JWT_EXPIRE_MINUTES` | `1440` | JWT 有效期（分钟） |
| `RDTOOLS_AUTH__ALLOW_REGISTRATION` | `true`（`compose.yaml` 中为 `false`） | 是否允许自助注册 |
| `RDTOOLS_AUTH__MICROSOFT__CLIENT_ID` / `__CLIENT_SECRET` / `__TENANT_ID` / `__REDIRECT_URI` | 占位 / `http://localhost:8000/api/v1/auth/microsoft/callback` | Microsoft Entra ID OAuth 配置 |
| `RDTOOLS_AUTH__GITHUB_CLIENT_ID` / `__GITHUB_CLIENT_SECRET` | `""` | GitHub OAuth 配置 |
| `RDTOOLS_AUTH__OIDC_CLIENT_ID` / `__OIDC_CLIENT_SECRET` / `__OIDC_TOKEN_URL` / `__OIDC_PROFILE_URL` | `""` | 通用 OIDC 配置 |

### 2.4 AI 与编码代理

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_AI__DEFAULT_PROVIDER` | `openai` | 默认提供商：`openai`、`anthropic`、`google`、`local` |
| `RDTOOLS_AI__PROVIDERS__<NAME>__API_KEY` / `__MODEL` / `__API_BASE` | — | 原生多厂商配置（`<NAME>` 为 `OPENAI`、`ANTHROPIC`、`GOOGLE`、`LOCAL`）；优先级高于下方简写 |
| `RDTOOLS_AI__OPENAI__API_KEY` / `__MODEL` / `__API_BASE`（其余厂商同理） | `local` 默认 `http://localhost:11434/v1` | Go 简写配置变量 |
| `RDTOOLS_AI__DRAFT_TIMEOUT_SECONDS` | `60` | AI 模型请求超时秒数 |
| `RDTOOLS_AI_STUB_RESPONSES` / `RDTOOLS_AI__STUB_RESPONSES` | `false` | 仅非生产/E2E 调试可用；`production` 下启用会直接拒绝启动 |
| `RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT` | `./delivery_artifacts` | 交付产物持久目录（镜像内 compose 设为 `/app/uploads/delivery_artifacts`） |
| `RDTOOLS_CODE_AGENT__WORKSPACE_ROOT` | `./code_agent_workspaces` | 编码运行隔离工作区根目录 |
| `RDTOOLS_CODE_AGENT__ENABLED` / `__DEFAULT_AGENT` / `__AGENTS` | — | 外部编码 CLI 目录（JSON 数组）与启用开关 |
| `RDTOOLS_CODE_AGENT__APPROVAL_WINDOW_HOURS` / `__TERMINAL_OBSERVATION_WINDOW_HOURS` | `24` / `1` | 审批恢复与终端观察窗口（小时） |

### 2.5 邮件发件箱（SMTP Outbox）

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_EMAIL__SMTP_HOST` / `RDTOOLS_EMAIL__SMTP_FROM` | `""` | 两者均非空时由 `api` 进程启用 `email_outbox` 异步投递 |
| `RDTOOLS_EMAIL__SMTP_PORT` | `587` | SMTP 端口 |
| `RDTOOLS_EMAIL__SMTP_TLS` | `true` | 是否启用 STARTTLS |
| `RDTOOLS_EMAIL__SMTP_USERNAME` / `RDTOOLS_EMAIL__SMTP_PASSWORD` | `""` | SMTP 凭据（留空表示不认证） |
| `RDTOOLS_EMAIL__APP_BASE_URL` | `http://localhost:5173` | 邮件通知跳转基址 |

### 2.6 可选功能开关

所有导航/模块开关均默认 `false`（`RDTOOLS_FEATURES__<NAME>=true|false`），支持：
`INSIGHTS`、`REPOS`、`TRACEABILITY`、`GANTT`、`LEAN_KANBAN`、`AI_AGENT`、`AI_SDLC`、`FIVE_WHYS`、`VALUE_MAP`、`PM_ASSESSMENT`、`PROCESSES`、`DEFECT_ANALYSIS`、`CUSTOM_DASHBOARD`、`METRICS`。

### 2.7 MCP 独立配置

`rdtools-mcp` 还支持 `-config`（或当前目录 `config.yaml` 的 `mcp` 段）与环境变量 `RDTOOLS_MCP__HOST`、`RDTOOLS_MCP__PORT`、`RDTOOLS_MCP__AUTH__REQUIRE_AUTH`、`RDTOOLS_MCP__AUTH__ALLOW_API_KEY`、`RDTOOLS_MCP__AUTH__ALLOW_JWT`、`RDTOOLS_MCP_TOKEN`（stdio 模式）。

---

## 3. 数据库迁移操作

Go 原生迁移工具位于 `backend-go/cmd/migrate`（内嵌全部 88 个历史版本，头版本 `20261120_0041`），不再使用 Alembic CLI，但继续读写 `alembic_version` 表与既有迁移历史。

| 命令 | 作用 |
|------|------|
| `rdtools-migrate status --schema public` | 查看当前数据库版本、head 与全部支持版本 |
| `rdtools-migrate up --schema public --target head` | 升级到最新版本 |
| `rdtools-migrate down --schema public --target <revision>` | 回退到指定版本（受有数据拒降护栏保护） |

生产升级前请先执行 `pg_dump` 备份，并在隔离库演练。

---

## 4. 常见问题

### 4.1 `config: RDTOOLS_DATABASE__URL is required` 或 `RDTOOLS_AUTH__JWT_SECRET is required`

- Go 进程不会自动读取 `.env`。本地直接运行请先在当前 shell 导出环境变量，或使用 `node --env-file=.env` / `docker compose --env-file .env`。

### 4.2 `ai.stub_responses is test-only and must be disabled when RDTOOLS_APP__ENVIRONMENT=production`

- 生产环境禁止开启 `RDTOOLS_AI_STUB_RESPONSES` / `RDTOOLS_AI__STUB_RESPONSES`，请确保其为 `false` 或未设置。

### 4.3 数据库连接失败或端口占用

- 检查 `RDTOOLS_DATABASE__URL` 协议与凭据（URL 保留字符需正确编码），确认 PostgreSQL 容器处于 `healthy` 状态。
- 若宿主机 `8080` 端口已被占用，在 `.env` 中设置 `RDTOOLS_PORT=127.0.0.1:18080` 后执行 `docker compose up -d` 重建 `backend` 服务。

### 4.4 AI 调用返回 `503 ai_not_configured` 或 `502`

- 运行 `curl http://127.0.0.1:8080/api/v1/ai/status` 检查 `configured` 与 `model`（绝不输出密钥）。
- 若网关返回 `404` 或 `502`，检查 `RDTOOLS_AI__DEFAULT_PROVIDER`、`API_BASE`、`API_KEY` 与模型名称是否与上游网关当前可用模型一致。
