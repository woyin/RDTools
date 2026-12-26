# 事项流转与看板容量

项目首次保存治理策略前，普通状态流转保留原有行为。读取策略时返回的默认值可供预览。首次保存时请明确设置两个开关，尤其是默认开启的 `enforce_on_done`。已保存策略的项目升级后会立即按现有配置检查。

## 试点步骤

以下治理接口以 `/api/v1/ai-governance` 为前缀。

1. 用具有编辑权限的账号向 `PUT /projects/{project_id}/policy` 提交下方示例。该示例只要求一项完成检查，生产项目应使用团队实际约定的条款。
2. 向 `PUT /work-items/{work_item_id}/spec-gate` 提交问题描述、验收条件、非目标、成功指标和至少一个非空上下文链接。流转到 `in_progress`、`start` 或 `started` 时检查这五项。
3. 验证契约后向 `PUT /work-items/{work_item_id}/dod-checks/contract_verified` 提交 `{"status":"passed"}`。流转到 `done` 时，所有启用的条款都须通过。自定义状态不会仅因所属分类而触发门禁。
4. 通过 `GET /projects/{project_id}/gate-events` 查看记录。手动评估的豁免理由只适用于该次评估，后续写入会重新检查。

```json
{
  "require_spec_gate_on_start": true,
  "enforce_on_done": true,
  "enabled_clauses": ["contract_verified"]
}
```

## 处理 HTTP 409

| 原因 | 处理方法 |
|---|---|
| 缺规格或完成检查 | 按响应中列出的字段或条款补齐后重试。新建或跨项目移入时，先放入待办，再在目标项目补证。 |
| 列已满 | 先完成或移出已有事项。拥有编辑权限的成员也可调整限制。 |
| 版本冲突 | 重新加载事项，核对他人修改后再提交。 |

向 `PATCH /kanban/columns/{column_id}/wip` 提交 `{"wip_limit":3,"enforce_wip_hard":true}` 可开启硬限制。设置 `enforce_wip_hard` 为 `false` 并保留原上限即可改回仅统计。所有启用中的项目看板均参与检查，同一列覆盖的多个状态共用名额，列内流转不重复占用。已有超限事项不会被自动移走。

## 在看板与详情中恢复操作

项目看板、精益看板和事项详情根据 409 响应的 `code` 区分业务拦截与版本冲突。`spec_gate` 可打开该事项的规格编辑器，`dod_gate` 可逐项提交验证证据。独立验证需要选择实现人，当前账号作为验证人。提交后请关闭弹窗，再次拖动或选择目标状态。`wip_limit` 和 `project_entry` 只提供处理提示，不会自动重试。无 `code` 的版本冲突仍使用原有刷新流程。

精益看板按项目订阅 `work_item` 事件，将 400 毫秒内的连续变更合并刷新，包含卡片和指标。组合列以 `statuses` 列表为准，列表为空时使用 `status_key`。部署环境需启用 `RDTOOLS_FEATURES__LEAN_KANBAN=true` 才能从导航进入精益看板。

## 通用自动化的站内通知

通过 `POST /api/v1/automations-v2/projects/{project_id}/rules` 创建规则。下面的示例在高优事项发生状态变化时提醒负责人。

```json
{
  "name": "高优事项状态提醒",
  "trigger_event": "work_item.status_changed",
  "rql_condition": "priority = high",
  "is_active": true,
  "actions": [
    {"type": "notify_owner", "params": {"message": "请核对最新状态"}}
  ]
}
```

- 支持 `work_item.created`、`work_item.updated` 和 `work_item.status_changed`。一次状态变化同时属于更新事件。为两种事件分别配置规则会分别执行。
- 规则在事项写入事务中同步执行。启用的存量规则也会生效。RQL 只匹配本项目本次写入的事项，空条件表示匹配。执行前重新检查规则创建人的项目编辑权限。
- `notify_owner` 通知负责人，`notify_reporter` 通知报告人。每个动作独立投递一次。未分配接收人或关闭对应站内通知时跳过该动作。不会发送邮件或外部 IM。
- 每条规则使用独立保存点。某个动作不受支持或失败时，回滚该规则的全部通知，记录失败，其他规则可继续执行。仅数据库死锁和锁不可用会重试，含首次在内最多三次。事项整体回滚时通知和执行记录一起回滚。
- `GET /api/v1/automations-v2/projects/{project_id}/executions` 可查看执行结果。`POST /api/v1/automations-v2/rules/{rule_id}/dry-run` 统计当前项目可见的匹配事项，不投递通知。试运行不验证动作能否执行。

## 回归验证

在 `backend-go/` 下，使用已迁移的独立测试库设置 `RDTOOLS_TEST_DATABASE_URL` 后运行以下命令。未提供测试库时 PostgreSQL 用例会跳过。

```bash
go test -count=1 -v ./internal/api -run 'Test(TransitionGovernance|TransitionWIP|GenericAutomations)PG$'
go test -race -count=10 ./internal/api -run '^TestConcurrentWIPAdmissionPG$'
```
