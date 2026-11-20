// Package execution provides the first native persistent worker slice.
//
// 接入：创建 pgxpool（至少 3 个连接，search_path 固定为目标 schema），以及
// store.Open 返回的 Store。构造 Worker{Pool: pool, Store: s,
// Options: DefaultOptions(workerID)}，设置 Options.Maintenance.Generate、
// WorkspaceRoot、ApprovalWindow、TerminalWindow，再调用 Run(ctx)。
// Generate 可直接传现有 ai.Client.ChatCompletion；不切换 provider，不 fallback。
// 默认 lease=120s、task timeout=90s、poll=1s、drain=30s、backoff=30s，
// 同 worker 最大并发 lease=4。每个 Run 实例串行消费；多个实例共享数据库选取。
//
// Claim/ClaimTx：仅支持 system scheduled_task 的 daily_snapshot、ai_health、
// workspace_sweep。使用 FOR UPDATE SKIP LOCKED、项目行锁与 worker advisory
// xact lock；同项目已有任何 leased/running job 时暂不 claim，以免并发维护。
// attempt 序号累加、token 每次重新生成，claim 与 attempt 同事务提交。
// Unsupported 返回其他 pending action/kind 的数量；不消费、不伪成功、不修改
// agent/coding/approval/ai_automation/project_report 等尚无处理器的 lineage。
//
// Heartbeat 独立连接按 lease/3 续租，取消监控检查 owner/token/expiry。
// CompleteTx 在完成边界重新锁定并校验 lease，业务结果与 attempt/job 完成
// 同事务提交。Run 停止新 claim，等待当前任务至 drain 上限；超时取消 SQL/AI
// 上下文并保留未完成 lease，交由恢复处理。Generate 必须遵守 context 取消。
//
// RecoverTx 仅恢复已支持且通过 payload 校验的 system task，关闭旧 attempt，
// 再排为 pending；不能直接 claim 过期 lease。RetryTx 仅允许 transient 错误，
// 上限 3 次/累计 1800 秒，并检查未知 token、任务 $5 成本和项目 token capacity。
// 不能安全恢复或达到上限的 job 留 failed，写审计供人工处理；不创建新业务 run。
// CancelTx 是受信调用者的项目限定内部 API，不替代路由层权限校验。
//
// workspace_sweep 使用提交后删除协议，见 scheduler 包及 store 的删除接口。
// worker 只在已提交意图处理完且队列无待处理项后标成功。删除失败保留意图；
// 删除后最终 SQL 提交失败也保留原意图，后续重试可按 missing 完成落账。
// 原地修改/回滚事务不再能在审计提交前触发删除。
//
// 尚未实现：agent/coding 模型工具调度、checkpoint/receipt 治理、实时授权与
// approval resume、AI automation/report draft 生命周期、delegated children、
// webhook 消费。这些任务不能使用本维护 worker 代替完整执行链。
// AI 外部调用的费用/响应不会被数据库回滚；项目预算计费由 Generate 接入链负责。
// 本包不声称已完成上述剩余全量 Go 范围。
package execution
