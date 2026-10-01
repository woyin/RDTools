# RDTools 产品规划核验基线

核验日期：2026-09-30，Asia/Singapore。基线提交：`ee8f464908e67f085f667f7de75701991c3864f9`，加已有未提交工作区。本轮用户授权为产品范围、差距和计划修订，后续明确核心包含传统管理、工时、人员、依赖与自定义工作流，排除 JIRA 数据迁移。

## 当前实测

| 检查 | 结果 | 能证明什么 |
|---|---|---|
| 本地后端构造 Settings | 成功；OpenAI-compatible provider；模型 cline-pass/deepseek-v4.1-flash；凭据存在；模型与 resolver 一致；stub=false | 配置已加载，不证明网关可达或模型质量 |
| Embedding 与 SMTP | 均未配置 | 当前不能宣称语义检索或实际邮件投递可用 |
| 核心后端定向测试 | 186 passed，3 条日期弃用提示 | 配置、AI 状态、编号、层级、迭代、RQL、草稿采纳与项目事件的所测行为 |
| 管理能力定向测试 | 41 passed | 现有工时、容量、工作流、链接、项目与甘特的所测行为 |
| 前端定向测试 | 4 文件、34 passed | 看板、Backlog、详情、搜索组件的所测交互 |

配置检查只输出模型标识、主机、布尔状态，没有输出或保存密钥，未发起模型调用。后端测试通过 conftest 禁用用户 dotenv 并启用 stub，使用临时内存库，不升级或补列实际业务库。前端测试出现已有 React act 提示和 Node register 弃用提示；本轮没有修源码。

## 可复现命令

在 backend 运行：

```bash
uv run --extra dev pytest -q   tests/test_model_env.py tests/test_ai_status.py tests/test_work_item_keys.py   tests/test_work_item_hierarchy.py tests/test_sprint_membership.py   tests/test_sprint_lifecycle.py tests/search/test_rql_parser.py   tests/search/test_rql_compiler.py tests/test_ai_draft_adoption.py   tests/test_project_stream.py

uv run --extra dev pytest -q   tests/test_time_logs_api.py tests/test_capacity.py tests/test_workflow_design.py   tests/test_workflow_transitions.py tests/test_work_item_links_api.py   tests/test_projects_service.py tests/test_gantt_extra.py
```

在 frontend 运行：

```bash
npm test -- --run   src/__tests__/features/board/ProjectBoardPage.test.tsx   src/__tests__/features/backlog/BacklogPage.test.tsx   src/__tests__/features/work-item-detail/WorkItemDetailPage.test.tsx   src/__tests__/features/work-item-navigator/ItemNavigator.test.tsx
```

项目根目录的文档任务同步检查：

```bash
python3 docs/plans/2026-09-28-jira-replacement/render-tasks.py --check
```

## 本轮源码核查

AI 助手失败后使用固定回答和 mock 需求；项目详情、迭代与工作流存在样例兜底；详情 AI 面板为占位。TimeLog 列表/汇总未见项目可见性检查，hours 未设置正值校验；事项 links 写入仅检查对象可见性，未见编辑权限、阻塞环和两端读取过滤。GanttTask 独立维护事项字段且仅可选关联，项目创建未新增负责人 project_members 行。这些已进入 R01/PM01–PM04，属于源码发现，未做新的负向请求复现。

## 继承证据和未验证项

[2026-09-29 AI 冒烟](2026-09-29-ai-smoke.md)曾验证同模型的 chat、stream、Intake 和日报。本轮只核验配置加载，不沿用它证明当前网关状态。历史任务日志记录的全量、PG、迁移和 E2E 结果同样是继承证据。

本轮没有运行全量 BE/FE、pyright/ruff、前端构建、Alembic 迁移、PostgreSQL、性能基准、浏览器 E2E、LIVE 或团队试点；没有变更业务代码、AI 配置、数据库或任务验收状态。227 项后端和 34 项前端通过不能证明这些未测内容。下一轮实施必须按相关任务补证据。

原 50 项状态为 24 待验收、1 实施中、25 未开始。修订新增 12 项计划，4 项导入改为 out_of_scope；现有业务任务未升级，L02 重定义为无导入的新项目采用。修订清单共 62 项，58 项有效、4 项范围外。

## 文档交付校验

任务生成脚本 --check 通过，62 个 ID 唯一、58 项有效任务按依赖排序，无循环或指向范围外任务；JSON 与 Markdown 同步。检查 968 个本地文档链接，文件/目录目标缺失 0 项（不校验外网 URL 或 Markdown 锚点）。44 个旧文件均在归档位置存在，两份历史机器清单完整保留。

原 50 项 implementation 记录均保留，除明确排除的 4 项导入外，原业务状态全部保留。对开始时已有改动或未跟踪的 20 个 backend/frontend 文件进行内容哈希比较，均未改变。git diff --check 通过。未做浏览器文档渲染检查。
