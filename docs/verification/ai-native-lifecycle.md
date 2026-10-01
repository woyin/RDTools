# AI-Native 生命周期函数组合沙盘报告（2026-09-25 V05 / R35）

日期：2026-09-25  
基准 Commit：第 35 轮（`test(evals): end-to-end automated simulation of intent-to-release delivery chain`）  
评测命令：`cd backend && uv run pytest tests/test_ai_native_e2e_lifecycle.py -v`

2026-09-26 纠正（AN-F01，核对代码 `672c3298acea06fe694f9639e7b280101ac3f717`）：
原报告将此沙盘称为“全链路无断流 / 零接触发布”，该结论超出测试范围。
本测试不经过 HTTP/MCP 入口或独立 worker，不调用真实模型、容器、托管平台、CI 或部署。
测试直接创建事项/产物并调用各函数；产物使用固定摘要而非真实文件，规则未通过验证也能将事项置为 done。
下表的历史断言结果保留，但仅表示模拟中的函数行为，不能作为真实交付验收。
当前差距与后续入口级验证见 [差距分析 E09](../archive/plans/2026-09-26-ai-native-gap-closure/00-gap-analysis.md)
及 [AN-V01 / AN-L01](../archive/plans/2026-09-26-ai-native-gap-closure/06-validation.md)。

## 1. 评测目标

验证启发式分析、规约存储、静态审查、SHA 比对与状态流转函数在一个测试数据库中可以组合调用。
它不验证用户旅程、实际生产调用关系或真实发布。

## 2. 评测沙盘链路

```
模糊意图输入
  → ① Intake（保留原文与出处，仅进入 triage）
  → ② PO Agent 分析（无 LLM 时确定性降级为启发式模板）
  → ③ 人工确认规格并绑定（rule_id 跨修订稳定）
  → ④ 证据回传（MCP 契约形态：change_snapshot + pending_review 标记）
  → ⑤ 对抗评审闸门（静态扫描；含密钥即阻断）
  → ⑥ CI 强验证（P13：SHA 不匹配阻断，匹配 + success 才放行）
  → ⑦ 模拟状态完成（测试直接调用 ci_verified 处理函数至 done）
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

历史测试证明上述函数组合的断言成立。`human_status_edits=0` 是测试中的计数，
不是实际使用中无需补卡的证据；数据库中的 done 也不是已创建 PR、CI 通过、合并或部署的证明。
保留这组测试作为组件组合回归；生产入口链、故障恢复和真实验收分别由 AN-V01、AN-V02、AN-L01 补足。
