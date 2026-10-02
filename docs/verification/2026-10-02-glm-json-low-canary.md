# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-01-v1`。

所有样本为合成数据。报告中的程序结构检查不代替人工语义审阅；费用保持未知。

样本：3；人工复核待办：3。

| 功能 | 样本 | 全部自动检查通过 | 失败 | 所有检查项通过率 |
|---|---:|---:|---:|---:|
| create | 1 | 1 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 100% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 1 | 1 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 1 | 1 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 100% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-01 | create | passed | — | pending |
| refine-01 | refine | passed | — | pending |
| split-01 | split | passed | — | pending |
