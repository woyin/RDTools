# 2026-11-20 共享整合恢复记录

状态：实施中。未提交、未推送。根 Dockerfile、compose.yaml 和 CI 尚未替换。

## 已完成的本次验证

| 范围 | 命令（在 backend-go 执行） | 退出码及证据 |
|---|---|---|
| 429 前预算解码完整性 | `go test ./internal/store` | 0，0.689s；canonical USD 字符串测试仍在，未发现半成品 |
| wiki/comment 搜索 | `go test ./internal/api -run '^TestSearchWikiAndCommentsPG$' -count=1 -v` | 0，`/tmp/full-go-search-content.log`；Go 空库迁移、wiki version、评论 SHA256、跨项目隔离 |
| 注册任务处理器 | `go test ./internal/execution -count=1 -v` | 0，`/tmp/full-go-worker-registered.log`；真实 PG，含维护任务回归、未注册不消费、注册效果、过期恢复、空返回不得伪成功 |
| 受管 Agent | `go test ./internal/api -run '^TestManagedAgentsPG$' -count=1 -v` | 0，`/tmp/full-go-managed-agents.log`；密钥哈希、项目和实体 scope、重复 409、审计不泄密、停用身份及全部 key、管理员限制 |
| webhook/slack 通知 | `go test ./internal/store -run '^TestNotificationHTTPPG$' -count=1 -v` | 0，`/tmp/full-go-notification-http.log`；真实本地 HTTP、Slack metadata、持久化 sent/failed、重定向失败、默认出站边界阻断私网 |

数据库沿用已存在的 `rdtools-w1-pg`，端口 55439；日志与文档不写凭据。search 和 Agent 测试使用 Go 迁移创建并清理唯一 schema。

## 共享合同

- `execution.Options.Handlers map[execution.HandlerKey]execution.JobHandler` 在启动前配置，运行时不得修改。
- `HandlerKey{Action, Kind}`：`scheduled_task` 必须指定 kind，其他 action 不指定 kind；不能替换三个内建维护处理器。
- `JobHandler.Validate(Job) error`；`Execute(context.Context, Job) error`；`RecoverTx(context.Context, pgx.Tx, Job) error`。
- Execute 负责领域 checkpoint、受租约保护的业务落账、job 和 attempt 的最终完成。已处理的业务失败落库后返回 nil；基础设施错误向上传播。worker 检查 terminal 状态及 attempt 已关闭，不能靠 nil 返回声称完成。
- RecoverTx 收到已加锁的过期 job，必须关闭原 attempt 并将 job 改为 pending 或 terminal。worker 验证后才提交。未注册任务保持不消费。
- `Store.Begin(ctx)` 与 `Store.TransitionWorkItemTx(...)` 已导出供 MCP 批量事务使用。
- `WorkItemCreate.Entrypoint` / `WorkItemUpdate.Entrypoint` 空值保持 http；MCP 传 mcp。CreateWorkItemTx 保留既有权限、编号、排序、标签和审计逻辑，不自行提交。
- notifications HTTP 通过 `internal/outboundhttp` 校验并固定解析 IP；5 秒请求超时，不跟随重定向。email-status 只返回配置状态、host/from，不返回凭据。

## 接线与当前限制

已接入 worker 交付的 SecurityLevels、ProjectTemplates、ValueMaps、IMIntegration、OutboundWebhooks、Processes、Risks、Traceability、ImportExport、Workflows、Integrations。

Risks 的静态 action 路径与 projects milestone 变量路径冲突，因此使用独立 ServeMux，在主路由前只分派该组匹配的实际路径。capacities 的 PUT 路径也需要相同处理。此前 whole-mux 已通过；后续新增接线仍需最终重验。

capacities 已写入 `internal/store/executor_capacities.go`、`internal/api/executor_capacities.go` 和 PG 回归。最初验证被自动化分区编译中间态阻断；定义补齐后 `TestExecutorCapacitiesPG` 与 `TestHandlerRegistersWholeMux` 已通过，退出 0，日志 `/tmp/full-go-capacities.log`。

Redis：真实 Redis `go test ./internal/eventhints -race -count=1 -v` 退出 0，`/tmp/full-go-redis-hints.log`；SSE connected/unavailable 加既有事件 PG 回归退出 0，`/tmp/full-go-redis-sse.log`。可选配置 `RDTOOLS_EVENTS__REDIS_URL`，订阅提示只唤醒数据库读取，轮询持续运行。Store 提供提交后的 NotifyProjectEvent / NotifyRunEvent；领域写入发布与 run stream 等待仍需后续 owner 接入。

AI automation 已接现有 execution worker 内建 kind。真实本地 OpenAI HTTP 上游和 PG 测试 `TestAIAutomationWorkerPG` 通过；整个 execution 九项通过（`/tmp/full-go-runtime-integration.log`，该混合命令 cmd/server 夹具因未提供 PR 绑定失败，随后修正夹具单独通过）。任务、attempt、automation run、draft、usage 同事务完成；取消和恢复同步 run。未实现的 agent/coding/approval resume/report draft 仍保持明确缺口。

Integration canonical dispatcher 已接 scheduler 独立循环，持续排空入站回执并每分钟清理过期原始载荷。`TestIntegrationDeliveryLoopPG` 真库退出 0，`/tmp/full-go-scheduler-delivery.log`，验证实际 GitHub check 入账和 TTL 清理。

候选部署已写入 `docs/ops/full-go/`，compose 配置校验退出 0；根部署文件未切换。已新增 Redis v9.17.3 和维护 YAML fork v3.0.4 依赖并 tidy。第一次全Go真库回归因自动化定义中间态失败，日志 `/tmp/full-go-shared-resume-all.log`。第二轮 `go test ./... -count=1` 已退出 0，49 秒，日志 `/tmp/full-go-shared-resume-all-r2.log`。18 个包报告 ok，core-journey 包没有测试文件。已提供真实 PG 与 Redis 环境；本次默认非 verbose 输出不能据此断言所有可选测试均无 SKIP。此结果对应该轮源码，不代表未实现执行链或无 Python 部署已验收。

仍需继续：projects coding-agent-run 真实挂钩、agent/coding/approval resume/report draft 执行链、MCP 整合、默认部署最终切换。

MCP owner 另报告既有事项创建/修改缺自动关注、活动、通知和自动化副作用，批量流转审计也与 Python 汇总合同不同；已转 Main 协调 workitem-extras，尚未修复或验收。
