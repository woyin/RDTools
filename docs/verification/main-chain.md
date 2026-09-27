# 研发主链验证记录（O02）

日期：2026-09-13；2026-09-28 更新浏览器主链。对应任务：O02（依赖 A20/A22/A23/A25/A26/A27/D07/O01），补充 D19 的草稿审阅回归。

## 1. 自动化覆盖（固定 AI 响应，真实前后端）

浏览器测试 `frontend/e2e/main-delivery-chain.spec.ts` 在隔离栈上执行
（一次性 SQLite + `ai.stub_responses=true`，生产配置由安全校验拒绝），
以真实前后端与真实浏览器操作走完主链：

| 步骤 | 入口 | 断言 |
|---|---|---|
| 1. 事项来源 | WorkItems 粘贴整理→持久 PO 草稿→保存审阅版本→采纳 | 草稿进入 v2；采纳返回的事项可见 |
| 2. 人工排期 | 事项详情状态按钮 推进到 ready_for_planning | 刷新后仍在；后端状态一致 |
| 3. 测试草稿 | /test-cases?draft_id= 深链接载入审阅面板 | 采纳回执：已采纳 1 条用例 |
| 4. 测试失败 | API 创建执行+失败结果（create_bug_on_failure） | 生成缺陷并回链 |
| 5. 缺陷回链 | TestRuns 渲染"查看关联缺陷"并点击 | 跳转到缺陷事项详情 |
| 6. 人工发布记录 | API 创建发布+发布项关联同一条事项 | Releases 页面可见 |
| 7. 追溯闭环 | GET /test-runs/by-defect/{bug} | 反查来源执行 ID 一致 |

运行方式：`cd frontend && npm run test:e2e`（需先 `npx playwright install chromium`）。

D19 定向复跑命令：
`E2E_BACKEND_PORT=8000 E2E_STATE_DIR=/tmp/rdtools-e2e-d19 npm run test:e2e -- e2e/ai-drafts.spec.ts e2e/main-delivery-chain.spec.ts`。
2026-09-28 在一次性 SQLite 行为栈上 **3 passed**。该启动器通过 `Base.metadata.create_all()` 使用当前 ORM schema；它验证应用行为，不验证 Alembic 历史迁移。

## 2. 手工验收清单（真实模型路径，LIVE 前置）

以下步骤需要真实 AI provider 与实际项目数据，待真实团队试用时逐项记录
（对应 O03 的 dogfood 记录）：

1. 真实模型生成事项整理与测试用例草稿的质量抽查。
2. 测试失败→缺陷创建→修复→回归通过 的完整闭环演练。
3. 发布记录与实际发布产物（tag/包）核对。
4. 权限拒绝路径：以受限成员身份尝试越权操作并确认提示。
5. 多人并发的版本冲突（409）提示与刷新恢复体验。

## 3. 已知边界

- 自动化链中的 AI 内容来自固定响应 stub，仅验证程序行为与状态流转，
  不验证模型质量（模型质量评测见 T23–T25）。
- 发布步骤使用后端 API 与 Releases 页面展示；发布自动化（真实 PR/CI）
  属 P 组与 O04 的 LIVE 验收范围。
- 本文档随主链回归的演进持续更新；失败运行保留 trace 供诊断。
