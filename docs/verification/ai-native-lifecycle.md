# AI-Native 生命周期端到端基准评测报告（V05 / R35）

日期：2026-09-25  
基准 Commit：第 35 轮（`test(evals): end-to-end automated simulation of intent-to-release delivery chain`）  
评测命令：`cd backend && uv run pytest tests/test_ai_native_e2e_lifecycle.py -v`

## 1. 评测目标

验证 AI-Native 改造后的全链路无断流：从**模糊意图输入**到**零接触发布**，全部阶段在同一事实数据库上贯通，且无任何环节伪造成功状态。

## 2. 评测沙盘链路

```
模糊意图输入
  → ① Intake（保留原文与出处，仅进入 triage）
  → ② PO Agent 分析（无 LLM 时确定性降级为启发式模板）
  → ③ 人工确认规格并绑定（rule_id 跨修订稳定）
  → ④ 证据回传（MCP 契约形态：change_snapshot + pending_review 标记）
  → ⑤ 对抗评审闸门（静态扫描；含密钥即阻断）
  → ⑥ CI 强验证（P13：SHA 不匹配阻断，匹配 + success 才放行）
  → ⑦ 零接触发布（ci_verified 事件驱动至 done，人工改卡次数为 0）
```

## 3. 数据集

`backend/evals/datasets/ai_native_lifecycle.json`：

| 用例 | 类别 | 覆盖阶段 |
|---|---|---|
| `AI-EVAL-001` | full_lifecycle | ①→⑦ 全链路 |
| `AI-EVAL-002` | governed_drift | 架构漂移治理 + ADR 修订提案 |

## 4. 执行结果（AI-EVAL-001 happy path）

| 断言 | 结果 |
|---|---|
| Intake 保留原文且初始为 `needs_triage` | ✅ |
| PO 启发式模式输出 ≥1 条澄清问题、≥3 条 GWT 规约 | ✅ |
| 规约绑定后 `rule_id` 首条稳定、其余自动生成且唯一 | ✅ |
| DoD 汇总 `total ≥ 3` 且初始 `all_passed=false` | ✅ |
| `agent_run_started` 事件 → `in_progress`（零人工） | ✅ |
| 证据 manifest 含 `review_state=pending_review` + head_revision | ✅ |
| `evidence_emitted` 事件 → `needs_validation`（零人工） | ✅ |
| 对抗评审：干净 diff 不阻断 | ✅ |
| 对抗评审：硬编码密钥 diff 必然阻断（forbidden 不变量） | ✅ |
| P13：SHA 不匹配 → `stale_revision` 且 `can_promote=false` | ✅ |
| P13：SHA 匹配 + success → `verified` 可放行 | ✅ |
| `ci_verified` 事件 → `done`，`human_status_edits=0` | ✅ |
| 审计日志 ≥3 条受治理流转记录（非人工覆盖） | ✅ |
| 模拟全程 < 30 秒 | ✅ |

## 5. 治理用例（AI-EVAL-002）

- 受治理框架（celery 等）导入被标记为 `framework_adoption` 漂移；
- 生成 `requires_human_review=true` 的 ADR 修订提案；
- `auto_merge_drifting_change=false` 不变量成立。

## 6. 结论

全链路 7 个阶段在同一事务事实库上贯通：**没有任何阶段需要人工"补卡"**，状态流转全部由真实证据事件驱动；所有 AI 产出（PO 规约、对抗评审结论）均为草稿/证据形态，正式变更仍由受治理的用例模块与审计日志背书。评测可重复执行，作为后续回归门禁。
