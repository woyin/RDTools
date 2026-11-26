# RDTools Go 后端

Go 后端提供完整 HTTP API（含嵌入 OpenAPI/Swagger/ReDoc）、静态前端、103 工具 MCP、持久任务执行器、调度器、邮件 outbox、88 版本历史迁移和管理员 CLI。默认 Dockerfile、compose、CI/CD、前端类型生成与 E2E 全部脱离 Python，遗留 `backend/` 已移除。

最终验收全部通过：移除 `backend/` 后 Go build/vet 及 20 包真 PG+Redis 测试、537/537 路由门禁、前端零 Python 类型生成/typecheck/lint/328 测试/build、43/43 纯 Go Chromium E2E、真实根镜像（零 Python）、15 项根 compose 旅程与真实云端模型容器冒烟均退出 `0`。完整命令、镜像 digest 与外部未测边界见 [最终验收](../docs/plans/2026-11-18-full-go/final-acceptance.md)。

## 构建与测试

需要 Go 1.26、PostgreSQL；Redis 为可选事件提示服务。测试用 `RDTOOLS_TEST_DATABASE_URL` 和 `RDTOOLS_TEST_REDIS_URL` 指向隔离服务。

```sh
go build ./...
go vet ./...
go run ./cmd/codecheck
go test -count=1 ./...
```

数据库集成用例使用 Go 历史迁移创建并清理独立 schema。部分早期夹具需要数据库 public schema 已迁移到 head。未配置数据库时可能 SKIP，不能将该结果当作真库证据。

## 进程入口

```sh
go run ./cmd/migrate up --schema public --target head
go run ./cmd/admin create-admin --username admin --email admin@example.com
go run ./cmd/server api
go run ./cmd/server worker --drain-timeout 30
go run ./cmd/server scheduler --poll-seconds 60 --catch-up-days 3
go run ./cmd/mcp --transport http
```

管理员密码通过交互终端或标准输入输入，不在命令参数中传递。迁移识别原 alembic_version，支持 88 个历史版本（头版本 `20261120_0041`）及受保护的降级，不运行 .py。禁止绕过有数据拒降护栏。

worker 内建维护任务和 AI automation，并注册报告草稿、Agent 和 coding run 处理器。领域结果与 job/attempt 使用租约和事务保护。scheduler 写意图，并消费已验证签名的集成回执、清理过期原始载荷。API 负责 SMTP outbox 生命周期。外部编码 CLI 需要操作方提供可用的可执行文件，不能从接口注册推断它已安装。

## 部署配置

- `RDTOOLS_DATABASE__URL`：支持 postgres://、postgresql:// 和原 postgresql+asyncpg://。
- `RDTOOLS_AUTH__JWT_SECRET`：必填。生产禁止 AI stub。`RDTOOLS_AUTH__ALLOW_REGISTRATION=false` 可关闭注册。
- `RDTOOLS_LISTEN_ADDR`：开发默认 :8082，镜像与根 compose 使用 :8000；宿主映射 `${RDTOOLS_PORT:-8080}:8000`。
- `RDTOOLS_BUILD_COMMIT`：`/health/version` 返回构建标识。
- `RDTOOLS_EVENTS__REDIS_URL`：可选。Redis 仅提示新事件，数据库持续轮询作为真源。
- `RDTOOLS_CODE_AGENT__WORKSPACE_ROOT`、`RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT`：工作区及交付产物持久目录。
- `RDTOOLS_AI__DEFAULT_PROVIDER` 和 `RDTOOLS_AI__<PROVIDER>__API_KEY` / `__MODEL` / `__API_BASE`：原生支持 OpenAI/local、Anthropic、Google。根 compose 同时保留旧 OPENAI providers 前缀及 CPA 变量回退。
- `RDTOOLS_OBSERVABILITY__METRICS_ENABLED`：默认 true，控制 GET /metrics。HTTP 请求计数、错误、耗时和活动连接由实际请求产生。

API 托管 ./static，SPA 导航回退 index.html；API、MCP、health 和 metrics 不被静态回退吞掉。缺失静态资产返回404。`rdtools-server readiness` 用 Go HTTP 客户端检查 /health/readiness；Docker 不依赖 curl 或 Python 探针。

MCP 同时挂载在 API 主 mux，并有独立 rdtools-mcp HTTP/SSE/stdio 入口。103个工具及权限策略已完成清单对照。工具数量不等于全部外部效果已实跑。

## 验证边界

真库 Go、provider 本地 HTTP、MCP、前端测试的准确结果以最终验收记录为准。真实云端模型、OAuth 厂商和 GitHub 发布成功路径没有由本轮本地测试证明。当前另有无项目受管 Agent 启动及远端 open_pr 的内部实现缺口；这两项不能归为单纯外部未测。旧版本提示词、错误体及全部模型输出等价性未逐项穷举。
