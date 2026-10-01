# RDTools

RDTools 面向研发团队，目标是替代日常的传统项目管理与敏捷管理，覆盖工时、人员分配、依赖、看板、迭代、缺陷、报表和自定义工作流，并内嵌需求完善、拆分及可控 AI 自动化。不需要迁移 JIRA 数据。

当前功能与尚待交付的能力见 [用户指南](docs/user-guide.md)；范围、差距及实施顺序见 [最新计划](docs/plans/2026-09-28-jira-replacement/README.md)。计划不代表已实现或已通过团队验收，全部文档入口见 [docs/README.md](docs/README.md)。

- 前端：React + Vite
- 后端：FastAPI + SQLAlchemy（异步）
- 数据库：本地开发默认 SQLite；生产环境 PostgreSQL
- 数据库演进：Alembic

架构、领域术语和关键设计决策分别见 [架构文档](docs/architecture.md)、[项目上下文](CONTEXT.md) 与 [ADR](docs/adr)。

## 快速开始（本地开发）

要求：Python 3.14、[uv](https://docs.astral.sh/uv/)、Node.js 24 与 npm。

```bash
# 后端：安装依赖、初始化数据库并启动 API
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

另开一个终端：

```bash
# 前端：安装依赖并启动开发服务器
cd frontend
npm ci
npm run dev
```

本地默认使用 `backend/rdtools.db`。如需使用其他数据库，设置 `RDTOOLS_DATABASE__URL`；例如：

```bash
export RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools@localhost:5432/rdtools'
```

## 验证命令

在提交前执行与 CI 一致的关键检查：

```bash
# Backend
cd backend
uv run --extra dev pytest
uv run --extra dev pytest \
  --cov=app.work_items.status --cov=app.work_items.intake \
  --cov=app.work_items.operations --cov=app.work_items.queries \
  --cov-branch --cov-fail-under=90 \
  tests/test_work_item_status_use_case.py tests/test_work_items_api.py \
  tests/test_work_item_intake.py tests/test_work_item_queries.py
uv run python -m compileall app
uv run pyright app scripts
uv run ruff check app scripts

# 验证一条全新的迁移链及其最终 schema
db_dir="$(mktemp -d)"
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$db_dir/rdtools.db" uv run alembic upgrade head
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$db_dir/rdtools.db" uv run alembic check
```

```bash
# Frontend
cd frontend
npm run lint
npm test
npm run typecheck
npm run build
```

`alembic check` 是 schema 漂移检查：它确认最新迁移得到的数据库结构与当前 SQLAlchemy 模型一致。CI 会自动运行空数据库升级和该检查。

事项状态流转性能基准（需要一个已完成迁移的本地 PostgreSQL）：

```bash
cd backend
RDTOOLS_DATABASE__URL='postgresql+asyncpg://rdtools:rdtools@localhost:5432/rdtools' \
  uv run python scripts/benchmark_work_item_status.py
```

基准在事务中运行并回滚数据，默认测量 100 个事项的 20 次批量流转；p95 必须不超过 300ms，且 SQL 语句数不得超过 12 条。

PostgreSQL 关键行为测试（revision CAS、原子批量流转、真实迁移链）只针对显式提供的临时测试数据库运行，本地 SQLite 测试不受影响：

```bash
# 起一个一次性数据库（名字必须包含 test）
docker run --rm -d --name rdtools-pg-test -e POSTGRES_PASSWORD=test \
  -e POSTGRES_DB=rdtools_test -p 54329:5432 postgres:17-alpine

cd backend
RDTOOLS_TEST_POSTGRES_URL='postgresql+asyncpg://postgres:test@localhost:54329/rdtools_test' \
  uv run --frozen --extra dev python -m pytest -q tests/postgres

docker stop rdtools-pg-test
```

未设置 `RDTOOLS_TEST_POSTGRES_URL` 时这些测试整体跳过；URL 的数据库名不含 `test` 时测试直接拒绝运行，避免误连业务数据库。CI 中的 `Backend (PostgreSQL)` 作业使用 PostgreSQL 17 服务容器自动执行同一套检查。

## 数据库迁移

迁移文件位于 `backend/alembic/versions/`，当前迁移图只有一个 head。不要用 `Base.metadata.create_all()` 取代迁移，也不要修改已经发布的迁移来承载新的业务变更。

```bash
cd backend

# 查看当前版本与唯一 head
uv run alembic current
uv run alembic heads

# 将现有数据库升级到最新版本
uv run alembic upgrade head

# 为模型变更生成候选迁移；提交前务必人工审阅生成内容
uv run alembic revision --autogenerate -m "describe_change"
```

任何模型变更都应包含一次显式的 Alembic 迁移，并通过上面的空数据库升级与 `alembic check`。生产升级前请先备份数据库，并在与生产版本相同的副本上验证。

## 生产部署

要求：Docker Engine 和 Compose plugin。

```bash
cp .env.example .env
# 替换所有占位符；每个 secret 都应使用不同的随机值。
# 当前服务只支持一个 Web worker；将 .env 中 WEB_CONCURRENCY 设为 1。
openssl rand -hex 32

docker compose up -d --build
docker compose ps
curl --fail http://127.0.0.1:8080/healthz

# 仅首次部署：交互式创建系统管理员
docker compose exec backend python -m app.cli create-admin \
  --username admin --email admin@example.com
```

服务入口为 `http://127.0.0.1:8080`。Nginx 将 `/api/` 转发给后端；后端在开始提供流量前会执行 `alembic upgrade head`。

后端当前要求单 Web worker（默认 `WEB_CONCURRENCY=1`）：后台执行仍在 Web 进程内进行，多个 worker 无法共享进程内定时器，也无法在进程中断后恢复任务。把 `WEB_CONCURRENCY` 设为其他值会在启动时失败并给出解释；独立 worker 部署在后续计划中单独交付。

面向互联网部署时，请在受信任的反向代理终止 TLS，设置 `RDTOOLS_PUBLIC_ORIGIN=https://rdtools.example.com`，将 `FORWARDED_ALLOW_IPS` 限制为代理网段，并定期备份 `postgres-data` 与 `uploads` 卷。

## 运维

```bash
# 日志
docker compose logs -f --tail=200 backend frontend postgres

# 数据库备份
docker compose exec -T postgres pg_dump -U rdtools -d rdtools > rdtools.sql

# 数据库恢复（维护窗口内执行）
docker compose exec -T postgres psql -U rdtools -d rdtools < rdtools.sql

# 升级镜像与服务；入口脚本会应用迁移
docker compose build --pull
docker compose up -d
```

不要提交 `.env`、数据库备份、上传文件、OAuth 凭据或 AI API 密钥。
