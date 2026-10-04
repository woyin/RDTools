# 第 5 轮修复后的完整模型评测汇总（R4-E01 闭合证据）

- 运行日期：2026-10-04（UTC），代码提交：`526d5a5067a725d4d3ac147a00971675b9dd2052`（master，本轮 7 个原子提交之后，评测期间未修改任何代码或提示词）。
- 模型：`.env` 配置 `cline-pass/glm-5.3-flash`，服务端报告 `z-ai/glm-5.3-flash`（网关 gateway.example.invalid）；每例单次调用、无自动修复重试；费用未知（网关无已验证定价）。
- 两份原始输出已入库 `eval-artifacts/` 并登记于 `docs/verification/raw-evidence-manifest.json`（raw-088～raw-091，含 sha256、字节数、提交 SHA、模型名）。

## 核心需求评测 92 例（evals/datasets/ai_requirement_quality_suite.json，含 28 例 holdout）

- 原始输出：`eval-artifacts/requirement-core92-final.json` / `.md`；模式 live；13:19:16–14:19:41 UTC；P50/P95 延迟 2400/9268 ms；131,735 token。
- 首次产品契约通过：84/92（91.3%）；自动契约通过：86/92；契约+语义通过：28/92。
- 契约拒绝 8 例：create-08、split-01、split-18、split-21、split-22、holdout-refine-08、holdout-split-05、holdout-split-07（模型输出格式/子任务数错误或生成失败，属模型质量问题，与第 5 轮修复项无关联；对比基线：同一批原始输出经第 5 轮修改前代码（e103f80）重放评分，契约/语义通过集合完全一致，证明本轮修改零回归）。
- 第 4 轮问题清单引用的三个用例本次全部通过（契约+语义均过）：refine-06、split-09、holdout-create-03。

## 扩展管理类评测 100 例（evals/datasets/ai_management_features.json，triage 30 例含组件/标签/父级史诗 6 字段期望）

- 原始输出：`eval-artifacts/management-100-final.json` / `.md`；模式 live；P50/P95 延迟 2764/11330 ms；96,107 token。
- 契约+语义通过：97/100；拒绝：triage-01、triage-07、triage-13（1 例执行失败、2 例字段不匹配）。
- 分项通过：duplicates 30/30、nl_query 40/40、triage 27/30。triage 六字段正确率：类型/优先级/负责人/父级史诗 96.7%，组件 93.3%，标签 93.3%，父级均为合法 epic（parent_is_epic 96.7%）。

## 无来源规则检查（R4-S01～S03 确定性门）

- **无来源规则类错误数量：0**。全部 92 例输出中，不存在任何被采纳为事实/验收标准却无法在原文找到来源的权限、禁止、例外或适用范围语句。
- 确定性门运行情况：7 条改写式（paraphrase）规则语句被降级为「待确认问题」（create-06、create-14、holdout-create-01、holdout-create-03、holdout-create-06 等），未进入验收标准；28 条已引用原文的规则语句被按原文逐字补录进验收标准（protocol_projected），保证原文规则不丢失。
- 说明：`source_fact_present` 旧检查在全量集上的通过率为 0，原因是该检查要求期望值中的「；」拼接多事实字符串逐字出现于输出 JSON，属既有评测器特征，与模型输出质量和本轮修改无关（修改前后代码重放评分完全一致，见上）。
