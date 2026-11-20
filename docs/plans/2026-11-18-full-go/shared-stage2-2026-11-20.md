# 2026-11-20 第二阶段共享收口

状态：本阶段定向验证通过。全量迁移与无 Python 容器验收仍进行中。未提交、未推送。

## 实现

- 创建事项的自动关注、项目活动、AI 草稿自动化入队统一置于 Store.CreateWorkItemTx。HTTP/MCP 共用，MCP 删除局部重复调用。
- 更新及流转事项的活动、描述新增提及、指派关注、指派通知、状态关注者通知统一置于 Store 写事务。WorkItemUpdate.Email 承接当前入口邮件配置。普通更新不虚构 work_item_updated 自动化事件；该事件遵循原重排入口。
- 工作项状态流转及批量预检接 EnsureWorkflowTransitionTx。批量使用无单件审计事务入口，MCP 保留唯一 bulk 汇总审计。现有 MCP PG 回归验证副作用与唯一审计。
- release/test_run 状态更新统一调用 Store.UpdateTestingLifecycle，在同一事务锁定旧状态、检查 workflow、执行 status_changed/ready 自动化、保存数据。
- 测试结果 failed/blocked 创建和更新在事务内触发 test_failed。创建缺陷仍使用 CreateWorkItemTx，共同回滚。
- MCP 注册进入 API 主 mux，传入 JWT、AI、Email、ArtifactRoot。新增 RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT，默认 ./delivery_artifacts。
- RegisterWorkItemExtraRoutes 已接入主 mux。其他 AI worker 的活跃路由与作业交付尚待后续。
- cmd/server 使用 FrontendHandler 托管 ./static；已存在资产直接返回，无扩展名前端导航回退 index.html，缺失资产保持404，API/MCP/health 路径保留后端响应。
- `server readiness` 使用 Go HTTP 客户端探测 /health/readiness，固定四秒超时、不使用代理、不跟随重定向，仅接受 HTTP200 JSON 响应；不加载数据库或调用 Python。
- docs/ops/full-go 候选 Dockerfile 加前端 npm 构建及 static 复制，候选 compose 加 artifacts 卷，只有 API 使用 HTTP readiness，worker/scheduler/mcp 禁用该探针。CI 候选独立保存，不启用默认工作流。

## 本次证据

| 命令或范围 | 结果 | 日志 |
|---|---|---|
| go test ./internal/store -count=1，真实 PG | 退出0，5.103s；之后补充批量workflow预检由MCP PG覆盖 | /tmp/full-go-write-effects-store.log |
| Batch1 delivery/insights 加主mux、static、事务原子回滚，20项 -v -count=1 | 退出0，20 PASS，0 SKIP，7.247s | /tmp/full-go-batch1-final-r2.log |
| go test ./internal/mcp ./cmd/server -count=1 -v，真实 PG | 退出0，MCP6项及cmd/server2项全部PASS，无SKIP | /tmp/full-go-mcp-server-shared.log |
| 静态及readiness独立命名文件 go test | 两命令退出0，0.319s/0.321s | 本轮工具输出 |
| docker compose -f docs/ops/full-go/compose.candidate.yaml config --no-interpolate --quiet | 退出0 | 本轮工具输出 |

Batch1 首轮退出1仅因新活动记录未在测试夹具清理，导致项目外键阻止删除；已在 ai_drafts_test.go 补活动、关注、通知和 outbox 清理顺序。故障注入的结果约束错误属于回滚用例预期，二轮该测试PASS。

新增 TestTestingLifecycleAutomationAtomicPG 实际创建 release_ready 通知规则，并在发布写入注入约束失败：状态、通知及 automation run 均回滚。再执行合法更新，通知和run各1行。

## 限制

候选镜像未在本阶段构建，容器旅程尚未验收。根 Dockerfile/compose/CI 未替换。真实外部 GitHub provider 成功路径未实跑。AI active endpoints、agent/coding/approval resume/report draft 执行链仍需对应 worker 交付。此前18包全Go通过属于前一轮源码证据，不自动扩展到本轮全部新变动；当前证据为上述定向测试。
