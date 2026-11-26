# 候选环境运维与恢复规程

更新日期：2026-11-20（同步至当前 Go + Compose 架构）。本规程说明独立环境验证、配对备份与隔离恢复步骤；目标生产域名的正式上线与人工签署由运维负责人按流程执行。

## 候选配置与启动

独立目录保存环境文件（权限 `0600`），不复制或污染开发 `.env`，不将完整 `docker compose config`（含密钥）写入日志。Compose 项目名必须独立，端口不得占用既有环境。数据库密码如含 URL 保留字符须编码，建议使用随机十六进制串。

```bash
# candidate.env 由运维创建，权限 0600，不提交
chmod 600 candidate.env
docker compose --env-file candidate.env -p rdtools-candidate config --quiet
docker compose --env-file candidate.env -p rdtools-candidate up -d --build
docker compose --env-file candidate.env -p rdtools-candidate ps
```

必须设置 `POSTGRES_PASSWORD`、`RDTOOLS_JWT_SECRET`、`RDTOOLS_PORT`（不再使用 `WEB_CONCURRENCY`）。公网入口须前置 HTTPS 与可信反向代理；生产配置（`RDTOOLS_APP__ENVIRONMENT=production`）强制关闭注册与 AI stub（`backend-go/internal/config/config.go` 在生产开启 stub 时直接拒绝启动）。

确认 endpoint / key / model、项目 AI 开关及预算后，可使用 `docs/ops/full-go/verify-live-ai.mjs` 或授权测试项目执行真实模型验证（失败保留输入、未采纳不写入、预算超限返回 `429`）。

## 健康、身份与权限

`rdtools-server readiness` 直接调用 `/health/readiness` 检测 PostgreSQL 连通性（默认由 `RDTOOLS_OBSERVABILITY__HEALTH_CHECK_DB=true` 控制）；Redis 仅作可选事件提示。

```bash
docker compose --env-file candidate.env -p rdtools-candidate exec backend rdtools-server readiness
docker compose --env-file candidate.env -p rdtools-candidate exec redis redis-cli ping
docker compose --env-file candidate.env -p rdtools-candidate exec backend rdtools-admin create-admin --username admin --email admin@example.com
docker compose --env-file candidate.env -p rdtools-candidate logs --tail 100 migrate backend worker scheduler mcp
```

管理员密码通过交互或标准输入读取，不进命令行参数。分别用管理员、项目成员、只读成员及项目外用户核对项目/事项/工时/附件/AI/MCP 权限边界（不保存明文 token/password）。启用自动化规则或外部编码 CLI 前，逐条确认权限、工作区目录权限与预算上限。

## 配对备份与隔离恢复

停止业务写入（停止 `backend`、`worker`、`scheduler`、`mcp`），记录维护时间、源码提交号与迁移版本（`rdtools-migrate status --schema public`）。密钥由独立密钥系统保管，不放入数据归档。

```bash
mkdir -p backup && chmod 700 backup
docker compose --env-file candidate.env -p rdtools-candidate stop backend worker scheduler mcp
docker compose --env-file candidate.env -p rdtools-candidate exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-acl' > backup/database.dump
candidate_backend=$(docker compose --env-file candidate.env -p rdtools-candidate ps -aq backend)
docker run --rm --volumes-from "$candidate_backend":ro -v "$PWD/backup":/backup alpine:3.23 tar czf /backup/uploads.tar.gz -C /app/uploads .
shasum -a 256 backup/database.dump backup/uploads.tar.gz > backup/SHA256SUMS
```

隔离恢复示例（`restore.env` 必须使用隔离项目名、端口和密钥，源码与备份对应）：

```bash
shasum -a 256 -c backup/SHA256SUMS
docker compose --env-file restore.env -p rdtools-restore up -d postgres
docker compose --env-file restore.env -p rdtools-restore exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error --no-owner --no-acl' < backup/database.dump
docker compose --env-file restore.env -p rdtools-restore create backend
restore_backend=$(docker compose --env-file restore.env -p rdtools-restore ps -aq backend)
docker run --rm --volumes-from "$restore_backend" -v "$PWD/backup":/backup:ro alpine:3.23 tar xzf /backup/uploads.tar.gz -C /app/uploads
docker compose --env-file restore.env -p rdtools-restore up -d
```

恢复演练必须在全新隔离库与新卷执行，核对 `alembic_version`（当前 head `20261120_0041`）、项目/事项/工时/依赖/权限计数、附件哈希与交付产物引用，验证全部通过后方可考虑正式切换。

针对当前 Go 根镜像的完整隔离容器栈端到端验收脚本，见：

```bash
node docs/ops/full-go/verify-compose.mjs
```

该脚本使用独立临时项目、88 版本 Go 空库迁移、`rdtools-admin`、`rdtools-server readiness`、OpenAPI、Prometheus 指标、业务写读、MCP HTTP 103 工具发现与 scheduler/worker 闭环，并在退出前清理临时资源。

## 升级与回退边界

1. 升级前备份数据库与 `uploads` / `workspaces` 卷，保留当前镜像 digest 与提交号。
2. 新版 Compose 由 `migrate` 服务在 `backend` 启动前自动运行 `rdtools-migrate up --schema public --target head`（带数据库 session advisory lock）。
3. 仅当旧代码与新 schema 兼容时才可单独回退镜像。`rdtools-migrate down` 对存在业务收据/证据/质量反馈（`0040`）或无项目执行任务（`0041`）的数据库会触发拒降护栏，不作为生产默认回退方式；如需回退 schema，应在隔离库用配对备份恢复后核对新增数据再切换。

## 历史演练留档（2026-10-02）

> 说明：以下 2026-10-02 记录产生于历史 Python + `verify_backup_restore.py` 阶段（`20261001_0034`），`backend/` 已于全量 Go 迁移收官时移除；本节保留为历史演练追溯证据，不再使用 `python3` 命令。

- 2026-10-02 合成数据与 `--application-schema` 恢复演练曾验证 113 表记录数与 410 条约束/索引一致（SHA256 `fd83fe28...`，耗时 15.40s）。当前 Go 阶段的 88 版本空库迁移、历史数据升级与降级护栏验证见 [internal/migrate/README.md](../backend-go/internal/migrate/README.md) 与 [final-acceptance.md](plans/2026-11-18-full-go/final-acceptance.md)。
