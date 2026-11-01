# RDTools 部署与配置指南

本文档面向运维管理员，涵盖生产环境部署、配置详解及常见问题排查。

---

## 1. 生产环境部署方案

### 1.1 Docker Compose 部署（推荐）

仓库根目录提供 `compose.yaml`，包含五个服务。前后端打包在同一个镜像里：FastAPI 同时提供 API 和前端静态资源，不再有独立 nginx 容器。

| 服务 | 说明 |
|------|------|
| `postgres` | PostgreSQL 17，数据存于 `postgres-data` 卷 |
| `redis` | Redis 7，仅作事件提示，持久事件仍在 PostgreSQL |
| `backend` | FastAPI + uvicorn，同时托管前端构建产物；启动时自动执行 `alembic upgrade head`；对外暴露 `${RDTOOLS_PORT:-8080}` |
| `worker` | 持久任务执行 worker，复用同一个镜像与 uploads 卷 |
| `scheduler` | 常驻调度进程，只写定时 intent，由 worker 执行；不运行 uvicorn |

#### 步骤 1：准备 `.env`

```bash
cp .env.example .env
# 保留已有配置时不要覆盖现有 .env；将 WEB_CONCURRENCY 设为 1。
```

编辑 `.env`，用随机值替换三个密钥（缺一不可，compose 启动时会校验）：

```bash
openssl rand -hex 32   # 分别生成 POSTGRES_PASSWORD、RDTOOLS_APP_SECRET_KEY、RDTOOLS_JWT_SECRET
```

其他可选变量：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `RDTOOLS_PORT` | `8080` | 宿主机监听地址与端口，支持 `[host_ip:]port`；不写地址时 Docker 绑定 `0.0.0.0` |
| `RDTOOLS_PUBLIC_ORIGIN` | `http://127.0.0.1:8080` | 浏览器访问来源，用于 CORS；反向代理部署时改为 `https://<域名>` |
| `WEB_CONCURRENCY` | `1` | 当前只支持单 Web worker，其他值启动失败 |
| `FORWARDED_ALLOW_IPS` | `172.16.0.0/12` | 信任的反向代理来源网段 |

#### 步骤 2：构建并启动

```bash
RDTOOLS_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
docker compose ps        # postgres/redis/backend 有健康检查；worker/scheduler 应运行
```

`RDTOOLS_BUILD_COMMIT` 会写入镜像并显示在 `/health/version` 与 `/version.json`，便于核对部署版本；不设置时为 `unknown`。

健康检查端点（都由同一个应用进程提供）：

```bash
curl http://127.0.0.1:8080/healthz               # 纯文本 ok
curl http://127.0.0.1:8080/health/readiness      # 含数据库连通性
curl http://127.0.0.1:8080/health/version        # 镜像内嵌的提交号
```

#### 使用 CI 构建的镜像（可选）

推送 `master`、`main` 或 `v*` 标签时，`Container image` 工作流构建并推送一个镜像 `ghcr.io/woyin/rdtools`，backend、worker、scheduler 共用它（镜像内已含前端构建产物）。

标签包括分支名、`sha-<短提交>` 和 `v*` 的语义化版本；默认分支另有 `latest`。默认只构建 `linux/amd64`。Apple Silicon 或 arm64 服务器在 Actions 页面手动触发 `Container image`，把 `platforms` 填为 `linux/amd64,linux/arm64`。

改用预构建镜像：

```bash
echo "$GHCR_TOKEN" | docker login ghcr.io -u <github-user> --password-stdin   # 令牌需 read:packages
export RDTOOLS_IMAGE_TAG=sha-1234abcd
docker compose pull
docker compose up -d --no-build
```

三个应用服务共用同一个 `RDTOOLS_IMAGE_TAG`，避免版本错配；不设置时使用 `latest`。镜像沿用仓库可见性，私有仓库需先在部署主机登录 GHCR。仍可 `docker compose up -d --build` 从源码构建。

#### 步骤 3：创建首个用户

生产模式强制关闭公开注册（`auth.allow_registration=false`）。登录方式二选一：

- **OAuth 登录**：配置 Microsoft / GitHub / OIDC 后（见第 3 节），首次 OAuth 登录会自动创建用户；
- **密码登录**：用引导脚本创建首个管理员：

```bash
docker compose exec backend python -m app.cli create-admin \
  --username admin --email admin@example.com
```

> CLI 交互式读取密码。密码策略与注册接口一致，不符合时命令会报错。
> 已有用户提权：`docker compose exec backend python scripts/create_admin_user.py promote --username <用户名>`

其余成员由管理员在系统内创建，或配置 OAuth 后自助登录。

#### 步骤 4：配置 AI Provider（可选但推荐）

本轮已确认试点评测/运行模型为 `z.ai/glm-5.3-flash`。在独立候选环境文件中设置 `RDTOOLS_AI__PROVIDERS__OPENAI__MODEL=z.ai/glm-5.3-flash`；现有 `.env` 不修改。真实部署和验收由用户后续执行，不作为本轮开发完成前提。通用配置表中的代码默认值仍按源码记录。

把 OpenAI-compatible endpoint 写入 `.env` 的 `CPA_BASE_URL`、`CPA_API_KEY` 和单个 `CPA_MODELS`。Compose 会把它们作为进程环境变量传给后端；本地直接运行后端时，`Settings` 也会按 `backend/.env` → 仓库根 `.env` 的顺序读取这些配置（进程环境始终优先；原生 `RDTOOLS_AI__PROVIDERS__OPENAI__API_BASE`、`...__API_KEY`、`...__MODEL` 覆盖 CPA 别名，测试进程通过 `RDTOOLS_DOTENV_DISABLED=1` 完全不读 `.env`）。模型字段只能是单个模型标识。修改后运行 `docker compose up -d backend` 使其生效。未配置 Provider 时，后端 AI 接口返回配置错误，不影响其余管理接口。当前独立 AI 助手调用真实 `aiApi.chat`，失败显示错误并保留输入，没有固定回答兜底；欢迎语不是模型响应。试用环境须保持 `ai.stub_responses=false`，页面回答不能替代模型质量报告。

coding-agent 的容器模型访问使用 R09 受控代理：每次尝试创建内部 Docker 网络和短时令牌，agent 容器无法直接连接公网、宿主机、数据库或云 metadata 地址；只有代理能访问配置的 HTTPS 模型主机。启用该路径须显式设置 `code_agent.executor_mode=container` 与 `code_agent.container.network_mode=restricted`，并将 endpoint 主机加入 `allowed_egress_hosts`。模型代理镜像为 `rdtools-model-proxy:0.1.0`，构建命令和可重复容器探测见 [sandbox README](../backend/sandbox/README.md)。

当前标准 Compose backend 尚未接入 Docker CLI/daemon，也未配置宿主工作目录映射，因此不要在该 Compose 部署中启用 coding agent；worker 镜像、共享 workspace 与持久部署由 AN-R13 跟进。

#### 升级、备份与恢复

按[候选环境运维规程](release-candidate-operations.md)固定版本、停止写入、备份数据库及 uploads，并先在隔离环境验证恢复后再升级。不要直接 `git pull` 后启动，也不要将 SQL 覆盖恢复到运行中的正式库。Compose 卷名依项目名变化，使用挂载发现或 `--volumes-from`，不能假定为 `rdtools_uploads`。

#### 日志与排查

```bash
docker compose logs -f backend             # 生产模式输出 JSON 日志
docker compose logs --tail=100 scheduler   # 调度进程日志
docker compose ps                          # 健康状态
docker compose restart backend
```

#### 团队可访问部署（内网监听）

`RDTOOLS_PORT` 支持 `[监听地址:]端口` 语法。默认值 `8080` 让 Docker 绑定 `0.0.0.0:8080`，同网段成员可用宿主机 IP 访问。若监听地址限定为 `127.0.0.1`，则只有宿主机本机可访问。

让团队访问时，成对修改监听地址与公开来源：

```bash
RDTOOLS_PORT=0.0.0.0:18090
RDTOOLS_PUBLIC_ORIGIN=http://<宿主机内网 IP>:18090
```

规则：

- `RDTOOLS_PORT` 只写端口（如 `18090`）时 Docker 也绑定 `0.0.0.0`；显式写 `0.0.0.0:18090` 语义更清楚。只允许内网访问时，把 `0.0.0.0` 换成宿主机内网 IP。
- `RDTOOLS_PUBLIC_ORIGIN` 经 `compose.yaml` 写入 `RDTOOLS_APP__CORS_ORIGINS`（单元素列表）。浏览器跨域要求协议、主机、端口与实际访问地址完全一致，否则请求被拒绝。
- `FORWARDED_ALLOW_IPS` 默认 `172.16.0.0/12`，覆盖 Compose 容器网段，无需随端口修改。若在宿主机前新增反向代理，再改成代理网段。
- 宿主机 IP 由 DHCP 分配时会变化；变化后同步更新 `RDTOOLS_PUBLIC_ORIGIN` 并重启。

重启并验证（只改环境变量，无需 `--build`）：

```bash
docker compose up -d
docker compose ps
docker compose port backend 8000                  # 查看实际绑定地址
curl -fsS http://<宿主机内网 IP>:18090/healthz    # 期望输出 ok；请在成员机器上执行
```

`curl` 失败时，检查宿主机防火墙、内网路由，并确认 `docker compose port backend 8000` 显示 `0.0.0.0` 或内网 IP。

#### scheduler 服务（定时调度）

`scheduler` 常驻进程执行 `python -m app.execution.scheduler`。它复用同一个应用镜像，只向数据库写 intent，由 worker 执行；自身不启动 uvicorn，不影响“单 Web worker”约束，也不连接 Redis。

触发规则（UTC）：

| 时刻 | intent | 作用 |
|------|--------|------|
| 每日 00:00 后 | `daily_snapshot` | 写项目每日快照，报表数据来源 |
| 每日 00:00 后（补跑窗口内） | `ai_health` | AI 健康扫描 |
| 每 15 分钟 | `workspace_sweep` | 回收过期 workspace |
| 周一 09:00 后 | `ai_automation` | 按启用规则生成周报 AI 草稿 |

`compose.yaml` 已配置启动参数：

- `--poll-seconds 60`：tick 间隔。单 tick 失败后 5 秒重试，进程不退出。
- `--catch-up-days 3`：补跑最近 3 天遗漏的每日任务。

验证：

```bash
docker compose ps scheduler
docker compose logs --tail=100 scheduler
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "select snapshot_date, count(*) from sprint_snapshots group by 1 order by 1 desc limit 5;"'
```

预期：`ps` 显示进程运行；`sprint_snapshots` 在每日 UTC 00:00 后逐日新增。启动当天尚未到窗口时查不到新快照，属正常。

注意：

- `scheduler` 依赖 `postgres`、`redis`、`backend` 健康后启动，与 worker 相同；`backend` 健康表示 `alembic upgrade head` 已完成。
- 该服务没有 healthcheck。`restart: unless-stopped` 只在进程退出时重启，不能发现“进程存活但停止工作”。
- `scheduler` 未调用 `setup_logging`，正常 tick 的 INFO 日志不会输出，只有 WARNING/ERROR 可见。日志为空不代表进程未运行；请用 `ps` 状态和 `sprint_snapshots` 增长判断。

### 1.2 裸机部署（数据库配置）

生产环境建议使用 PostgreSQL，修改 `backend/config.yaml`：

```yaml
database:
  url: "postgresql+asyncpg://用户名:密码@主机:端口/数据库名"
  echo: false
  pool_size: 20
```

示例：
```yaml
url: "postgresql+asyncpg://rdtools:rdtools@localhost:5432/rdtools"
```

确保 PostgreSQL 用户已创建，且数据库存在。随后执行迁移：

```bash
cd backend
alembic upgrade head
```

---

## 2. 配置详解

以下所有配置项均定义于 `backend/config.yaml`，其数据结构对应 `backend/app/core/config.py`。

### 2.1 AppConfig（应用基础配置）

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `app.name` | string | `RDTools` | 应用名称 |
| `app.version` | string | `0.1.0` | 版本号 |
| `app.debug` | boolean | `true` | 调试模式，生产环境请设为 `false` |
| `app.secret_key` | string | `change-this-to-a-secure-random-string` | 应用安全密钥，用于会话签名 |
| `app.cors_origins` | list | `["http://localhost:3000", "http://localhost:5173"]` | 允许的 CORS 来源域名 |

### 2.2 DatabaseConfig（数据库配置）

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `database.url` | string | `sqlite+aiosqlite:///./rdtools.db` | 数据库连接 URL |
| `database.echo` | boolean | `false` | 是否打印 SQL 语句，调试时可开启 |
| `database.pool_size` | integer | `10` | 连接池大小 |

### 2.3 AuthConfig（认证配置）

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `auth.provider` | string | `microsoft` | 默认 OAuth 提供商：`microsoft`、`github`、`oidc` |
| `auth.microsoft.client_id` | string | `your-microsoft-client-id` | Microsoft Entra ID 客户端 ID |
| `auth.microsoft.client_secret` | string | `your-microsoft-client-secret` | Microsoft Entra ID 客户端密钥 |
| `auth.microsoft.tenant_id` | string | `your-microsoft-tenant-id` | Microsoft Entra ID 租户 ID |
| `auth.microsoft.redirect_uri` | string | `http://localhost:8000/api/v1/auth/microsoft/callback` | Microsoft 回调地址 |
| `auth.github_client_id` | string | `""` | GitHub App Client ID |
| `auth.github_client_secret` | string | `""` | GitHub App Client Secret |
| `auth.oidc_issuer` | string | `""` | OIDC Issuer URL |
| `auth.oidc_client_id` | string | `""` | OIDC 客户端 ID |
| `auth.oidc_client_secret` | string | `""` | OIDC 客户端密钥 |
| `auth.jwt_secret` | string | `change-this-to-a-secure-jwt-secret` | JWT 签名密钥，独立生成，无需与 `app.secret_key` 相同 |
| `auth.jwt_expire_minutes` | integer | `1440` | JWT 令牌有效期（分钟） |

### 2.4 AIConfig（AI 服务配置）

| 字段 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `ai.default_provider` | string | `openai` | 默认 AI 提供商：`openai`、`google`、`anthropic`、`local` |
| `ai.providers.openai.api_base` | string | `https://gateway.example.invalid/v1` | OpenAI API 地址 |
| `ai.providers.openai.api_key` | string | `""` | OpenAI API 密钥 |
| `ai.providers.openai.model` | string | `gpt-5.4` | OpenAI 模型名称 |
| `ai.providers.google.api_key` | string | `""` | Google API 密钥 |
| `ai.providers.google.model` | string | `gemini-2.5-pro` | Google 模型名称 |
| `ai.providers.anthropic.api_key` | string | `""` | Anthropic API 密钥 |
| `ai.providers.anthropic.api_base` | string | `""` | Anthropic API 地址 |
| `ai.providers.anthropic.model` | string | `claude-sonnet-4-20250514` | Anthropic 模型名称 |
| `ai.providers.local.api_base` | string | `http://localhost:11434/v1` | 本地模型 API 地址（如 Ollama） |
| `ai.providers.local.api_key` | string | `""` | 本地模型 API 密钥 |
| `ai.providers.local.model` | string | `llama3` | 本地模型名称 |

### 2.5 持久文件

当前 Settings 未定义 `storage.*`。Compose 将 uploads 挂载到 `/app/uploads`，交付证据目录由 `delivery.artifact_storage_root` 配置。S3、MIME 类型和上传上限不能通过旧版 `storage.*` 示例启用；如有对象存储需求需另行实施和验收。

### 2.6 EmailConfig（邮件通知配置）

JR-U09：站内通知可选地通过持久化发件箱（`email_outbox` 表）投递邮件。请求路径只入队，后台 worker 异步发送；失败按退避策略（30s/2m/10m/30m/1h）最多重试 5 次后标记失败并记录 `last_error`。

| 字段 | 类型 | 说明 |
|------|------|------|
| `email.smtp_host` | string | SMTP 服务器地址；与 `email.smtp_from` 均非空时启用邮件投递 |
| `email.smtp_port` | integer | SMTP 端口，默认 `587` |
| `email.smtp_tls` | bool | 是否使用 STARTTLS，默认 `true` |
| `email.smtp_username` | string | SMTP 登录用户名（为空则不认证） |
| `email.smtp_password` | string | SMTP 登录密码 |
| `email.smtp_from` | string | 发件人地址 |
| `email.app_base_url` | string | 邮件模板中跳转链接的站点基础地址，默认 `http://localhost:5173` |

环境变量形如 `RDTOOLS_EMAIL__SMTP_HOST`、`RDTOOLS_EMAIL__SMTP_PORT` 等。未配置 SMTP 时系统不产生任何邮件任务，`GET /api/v1/notifications/email-status` 返回 `{"configured": false, "message": "邮件未配置"}`；配置后同一端点返回主机与发件人（绝不回显密码）。每类事件可按用户在通知偏好中关闭 `email` 渠道（`RDTOOLS` 站内/邮件渠道独立开关）。

---

## 3. OAuth 配置

### 3.1 Microsoft Entra ID

1. 登录 [Azure Portal](https://portal.azure.com)
2. 进入 "Microsoft Entra ID" > "应用注册" > "新注册"
3. 填写应用名称，选择支持的账户类型
4. 添加平台：Web，重定向 URI 填写 `https://<your-domain>/api/v1/auth/microsoft/callback`
5. 注册完成后，记录 "应用程序(客户端) ID" 作为 `client_id`
6. 进入 "证书和机密" > "新客户端机密"，记录生成的 `client_secret`
7. 进入 "概述" 页面，记录 "目录(租户) ID" 作为 `tenant_id`

### 3.2 GitHub App

1. 登录 GitHub，进入 Settings > Developer settings > OAuth Apps > New OAuth App
2. 填写 Application name 和 Homepage URL
3. Authorization callback URL 填写 `https://<your-domain>/api/v1/auth/github/callback`
4. 创建后记录 Client ID 和 Client Secret

---

## 4. AI Provider 配置

### 4.1 OpenAI API Key

在 `config.yaml` 中配置：

```yaml
ai:
  default_provider: openai
  providers:
    openai:
      api_base: "https://api.openai.com/v1"
      api_key: "sk-xxxxxxxxxxxxxxxxxxxxxxxx"
      model: "gpt-5.4"
```

### 4.2 Anthropic API Key

```yaml
ai:
  default_provider: anthropic
  providers:
    anthropic:
      api_key: "sk-ant-xxxxxxxxxxxxxxxxxxxxxxxx"
      api_base: "https://api.anthropic.com"
      model: "claude-sonnet-4-20250514"
```

### 4.3 本地 Ollama

确保 Ollama 已安装并运行，默认监听 `http://localhost:11434`：

```yaml
ai:
  default_provider: local
  providers:
    local:
      api_base: "http://localhost:11434/v1"
      api_key: ""
      model: "llama3"
```

### 4.4 Coding Agent 进程环境变量收敛与安全 (R21)

ACP 驱动的编码子进程启动时实施严格的环境变量白名单与敏感信息隔离：

- **禁止继承基础设施密钥**：宿主机的 `DATABASE_URL`、`SECRET_KEY`、`JWT_SECRET`、`ADMIN_TOKEN`、`POSTGRES_*`、`REDIS_*` 及 `RDTOOLS_*` 安全密钥均被屏蔽，防止受执行代码通过环境泄露应用凭据。
- **显式白名单继承**：默认仅继承运行时必需的基础系统环境变量（如 `PATH`、`HOME`、`USER`、`LANG`、`TMPDIR` 等）及受控模型访问凭据（`ANTHROPIC_API_KEY`、`OPENAI_API_KEY` 等）。
- **代码发布凭据隔离**：Git 发布凭据（如 `GITHUB_TOKEN`）与模型访问凭据严格分离，不盲目注入编码执行环境。
- **可信本地扩展**：在 `code_agent.agents.<name>.allowed_env_keys` 中可配置显式允许继承的额外环境变量；敏感密钥即便配置在白名单或显式 `env` 中亦会被拦截拒绝，且异常与日志绝不打印密钥明文。

---

## 5. 文件存储

备份完整 uploads 卷，包含 `delivery_artifacts`，与数据库备份配对记录版本和时间。恢复后核对附件字节哈希、下载权限和交付证据引用，具体命令见[候选环境运维规程](release-candidate-operations.md)。

---

## 6. 环境变量覆盖

RDTools 支持通过环境变量覆盖 YAML 配置。规则为：

```
RDTOOLS_<SECTION>__<KEY>=value
```

前缀 `RDTOOLS_` 后接配置段名，嵌套层级用双下划线 `__` 分隔（段名与键名大小写与 `config.yaml` 一致）。

### 示例

| 环境变量 | 说明 |
|----------|------|
| `RDTOOLS_APP__DEBUG=false` | 关闭调试模式 |
| `RDTOOLS_DATABASE__URL=postgresql+asyncpg://user:pass@host/db` | 设置数据库连接 |
| `RDTOOLS_AUTH__JWT_SECRET=my-secret-key` | 设置 JWT 密钥 |
| `RDTOOLS_AI__DEFAULT_PROVIDER=anthropic` | 切换默认 AI 提供商 |
| `RDTOOLS_AI__PROVIDERS__OPENAI__API_KEY=sk-xxx` | 设置 OpenAI API 密钥 |

环境变量优先级高于 `config.yaml` 中的配置值。

---

## 7. Alembic 操作

所有 Alembic 命令均在 `backend` 目录下执行。

| 命令 | 作用 |
|------|------|
| `alembic upgrade head` | 升级到最新版本 |
| `alembic downgrade -1` | 回退一个版本 |
| `alembic history` | 查看迁移历史 |
| `alembic revision --autogenerate -m "描述"` | 自动生成新迁移脚本 |
| `alembic current` | 显示当前版本 |

---

## 8. CORS 配置

生产环境中，必须将前端域名加入 `cors_origins`：

```yaml
app:
  cors_origins:
    - "https://rdtools.yourcompany.com"
    - "https://admin.rdtools.yourcompany.com"
```

**注意**：
- 不要包含通配符 `*`
- 每个来源需完整包含协议和域名
- 如需支持子域名，请逐一列出或使用反向代理统一入口

---

## 9. 常见问题

### 9.1 ModuleNotFoundError

**现象**：启动时报错 `ModuleNotFoundError: No module named 'xxx'`

**解决**：确认虚拟环境已激活：
```bash
source backend/.venv/bin/activate
```

### 9.2 数据库连接失败

**现象**：后端启动时报数据库连接错误

**解决**：
- 检查 `database.url` 是否正确
- 确认 PostgreSQL 服务已启动
- 确认用户名、密码、数据库名无误
- 使用环境变量测试连接：`RDTOOLS_DATABASE__URL=...`

### 9.3 JWT 认证失败

**现象**：登录后 API 返回 401 Unauthorized

**解决**：
- 检查 JWT 密钥是否稳定、是否因升级意外改变；两个密钥无需相同
- 确认 `jwt_expire_minutes` 未过期
- 确认前端请求携带了正确的 Authorization Header

### 9.4 AI 调用失败

**现象**：AI 功能无响应或报错

**解决**：
- 检查 `ai.default_provider` 是否与已配置的提供商一致
- 确认对应提供商的 `api_key` 已正确填写且未过期
- 检查 `api_base` 是否可达（网络连通性）
- 查看后端日志获取详细错误信息
