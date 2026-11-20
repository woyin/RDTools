// 调度接入合同
//
// Store.ScheduleOnce / RunScheduler 写入持久化意图。TickTx 接受调用者事务，
// 使用与 Python 相同的 transaction advisory lock 和 job 唯一键。
// 默认补前三个 UTC 日期，再写当天两类任务和当前 15 分钟 sweep 窗口。
// 周一 UTC 09:00 后，活动 weekly_schedule/generate_ai_draft 规则生成
// 上周一至周日的 job 与 automation_run；dedupe 包含 rule ID、version 和周。
// 本包没有启动 worker。角色、连接 search_path、配置、claim/heartbeat、重试和
// job/attempt 完成由主会话接入。轮询错误通过 onError 上报，禁止空成功。
//
// Store.HandleScheduledTask(ctx, tx, lease, options) 验证项目、payload 窗口和
// 幂等键，并验证并锁定 job lease。daily_snapshot 复用既有 sprint 聚合、
// 自定义 workflow 分类和逐项快照；同日已有记录不覆盖。ai_health 从当前事务
// 构建项目上下文（含 learned constraints），通过 Generate 调用现有
// ai.Client.ChatCompletion，写 high/critical 风险的项目广播通知。
// 当前通知 schema 没有 Python 调用中的 channel 属性，因此写 channel_id=NULL。
// 缺少客户端、模型失败或格式错误均返回错误，不吞掉错误伪装成功。
// Generate 的 provider 配置与额外预算策略由调用者提供；不访问全局配置。
//
// workspace_sweep 要求明确绝对根路径与正 TTL。只删除 run-<当前run-id> 的
// 直接子目录，拒绝根目录、其他路径和目标 symlink。os.Root 将删除限制在打开
// 的根目录内。待审批 terminal、recent terminal、running run 保留；过期
// awaiting_approval 自动驳回并标 failed。关联 queued/running/recoverable job
// 或引用相同 workspace 的 attempt 保护目录。行锁避免 claim/recovery 竞态；
// 竞争锁返回错误让调用者重试。每次删除前重查当前维护任务 lease。
// 删除、缺失、不安全路径、受保护和失败结果均写 audit_logs。
//
// daily_snapshot/ai_health 的业务结果与 job/attempt 完成在同一事务提交。
// workspace_sweep 只写 workspace_delete_pending 审计意图，不在事务内删除。
// 调用者提交意图后，通过 DrainWorkspaceDeletionsForLease 在新连接读取已提交
// 意图，再校验当前 lease、路径、run 和关联 job 保护，执行删除并落账。
// 意图提交失败/回滚时目录不会删除；删除后结果提交失败时，原先已提交的意图
// 仍存在，重试按 missing 恢复路径清理和结果审计。worker 等删除队列清空后
// 才将 job/attempt 标为成功。独立维护可用 DrainWorkspaceDeletions，但调用者
// 必须拥有系统维护权限；外部 AI 调用不能通过 SQL 回滚撤销。
//
// ai_automation 入队合同已移植，执行明确返回 ErrAutomationNotImplemented。
// 尚缺规则实时状态/版本、活动 reviewer、项目权限/AI 功能开关、source revision、
// budget、weekly report draft 生命周期与取消/结果落账的完整执行编排。
// 不调用交互式 draft API 绕过这些检查，也不将该任务标为成功。
package scheduler
