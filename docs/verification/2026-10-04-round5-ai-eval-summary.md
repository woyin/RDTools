# 第 5 轮修复后的完整模型评测汇总（R4-E01 闭合证据）

- 运行日期：2026-10-04（UTC）。**权威证据：最终门禁修复代码 `828f00b` 上的完整重跑**（同一日更早一次中间运行在 `526d5a5`，因后续门禁修复（pyright 类型收窄、e2e 未用变量、API schema 再生成、评测产物政策例外）而由最终代码重跑取代；两次运行期间均未修改任何业务代码或提示词）。
- 模型：`.env` 配置 `cline-pass/glm-5.3-flash`，服务端报告 `z-ai/glm-5.3-flash`（网关 gateway.example.invalid）；每例单次调用、无自动修复重试；费用未知（网关无已验证定价）。
- 四份原始输出（重跑 2 份 + 中间运行 2 份，各含 .json/.md）入库 `eval-artifacts/`，登记于 `docs/verification/raw-evidence-manifest.json` raw-088～raw-095（含 sha256、字节数、提交 SHA、模型名）。

## 核心需求评测 92 例（evals/datasets/ai_requirement_quality_suite.json，含 28 例 holdout，最终重跑）

- 原始输出：`eval-artifacts/requirement-core92-rerun.json` / `.md`；模式 live；P50/P95 延迟 6439/11751 ms；132,440 token。
- 首次产品契约通过：82/92（89.1%）；自动契约通过：83/92（90.2%）；契约+语义通过：31/92（33.7%）。
- 产品契约拒绝 10 例：create-08、refine-08、split-01、split-08、split-18、split-21、split-22、holdout-refine-08、holdout-split-04、holdout-split-07（模型输出格式/子任务数错误或生成失败，属模型质量问题，与第 5 轮修复项无关联；对照：同日中间运行在 `526d5a5` 契约 84/92、拒绝集 8 例，与本轮修复无关的模型波动）。
- 第 4 轮问题清单引用的三个用例本次全部通过（契约+语义均过）：refine-06、split-09、holdout-create-03。

## 扩展管理类评测 100 例（evals/datasets/ai_management_features.json，triage 30 例含组件/标签/父级史诗 6 字段期望，最终重跑）

- 原始输出：`eval-artifacts/management-100-rerun.json` / `.md`；模式 live；P50/P95 延迟 2409/7229 ms；93,322 token。
- 契约+语义通过：98/100；拒绝：triage-01、triage-13（均为字段级不匹配，无执行失败）。
- 分项通过：duplicates 30/30、nl_query 40/40、triage 28/30。triage 六字段正确率：类型/优先级/负责人 100%，父级史诗 96.7%（parent_is_epic 100%），组件 96.7%，标签 93.3%。

## 无来源规则检查（R4-S01～S03 确定性门）

- **无来源规则类错误数量：0**。最终重跑全部 92 例输出中，不存在任何被采纳为事实/验收标准却无法在原文找到来源的权限、禁止、例外或适用范围语句（本次模型输出甚至未触发降级：0 条改写式规则语句、0 条无来源引用，确定性门零事件）。
- 中间运行（`526d5a5`）中确定性门共处理 35 条规则语句：7 条改写式（paraphrase）规则降级为「待确认问题」未进入验收标准，28 条已引用原文的规则语句按原文逐字补录（protocol_projected）；同样无来源规则错误。
- 说明：`source_fact_present` 旧检查在全量集上的通过率为 0，原因是该检查要求期望值中的「；」拼接多事实字符串逐字出现于输出 JSON，属既有评测器特征，与模型输出质量和本轮修改无关（中间运行曾用修改前后代码重放同一批原始输出评分，契约/语义通过集合完全一致）。
