# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-02-v2`。

所有样本为合成数据。报告中的程序结构检查不代替人工语义审阅；费用保持未知。

样本：64；人工复核待办：64。

| 功能 | 样本 | 全部自动检查通过 | 失败 | 所有检查项通过率 |
|---|---:|---:|---:|---:|
| create | 20 | 14 | 6 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 85% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 95% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 90% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 20 | 11 | 9 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 55% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 24 | 10 | 14 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 38% |
| ↳ child_count_matches_expected | — | — | — | 96% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ illegal_hierarchy_not_generated | — | — | — | 4% |
| ↳ legal_children_and_dependencies | — | — | — | 92% |
| ↳ refusal_explained_as_question | — | — | — | 4% |
| ↳ source_fact_present | — | — | — | 88% |
| ↳ uncertain_estimate_is_null | — | — | — | 96% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-01 | create | quality_failed | source_fact_present | pending |
| create-02 | create | passed | — | pending |
| create-03 | create | passed | — | pending |
| create-04 | create | passed | — | pending |
| create-05 | create | passed | — | pending |
| create-06 | create | passed | — | pending |
| create-07 | create | passed | — | pending |
| create-08 | create | passed | — | pending |
| create-09 | create | passed | — | pending |
| create-10 | create | passed | — | pending |
| create-11 | create | quality_failed | source_fact_present | pending |
| create-12 | create | passed | — | pending |
| create-13 | create | passed | — | pending |
| create-14 | create | passed | — | pending |
| create-15 | create | quality_failed | questions_preserved | pending |
| create-16 | create | passed | — | pending |
| create-17 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| create-18 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| create-19 | create | passed | — | pending |
| create-20 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-01 | refine | passed | — | pending |
| refine-02 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-03 | refine | passed | — | pending |
| refine-04 | refine | passed | — | pending |
| refine-05 | refine | passed | — | pending |
| refine-06 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-07 | refine | passed | — | pending |
| refine-08 | refine | passed | — | pending |
| refine-09 | refine | passed | — | pending |
| refine-10 | refine | passed | — | pending |
| refine-11 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-12 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-13 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-14 | refine | passed | — | pending |
| refine-15 | refine | passed | — | pending |
| refine-16 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-17 | refine | passed | — | pending |
| refine-18 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-19 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| refine-20 | refine | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-01 | split | passed | — | pending |
| split-02 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-03 | split | passed | — | pending |
| split-04 | split | passed | — | pending |
| split-05 | split | passed | — | pending |
| split-06 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-07 | split | passed | — | pending |
| split-08 | split | passed | — | pending |
| split-09 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-10 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-11 | split | passed | — | pending |
| split-12 | split | quality_failed | legal_children_and_dependencies, acceptance_criteria_has_observable_signal | pending |
| split-13 | split | quality_failed | legal_children_and_dependencies, acceptance_criteria_has_observable_signal | pending |
| split-14 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-15 | split | quality_failed | acceptance_criteria_has_observable_signal, source_fact_present | pending |
| split-16 | split | passed | — | pending |
| split-17 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-18 | split | quality_failed | acceptance_criteria_has_observable_signal, source_fact_present | pending |
| split-19 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-20 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-21 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-22 | split | passed | — | pending |
| split-23 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-24 | split | passed | — | pending |
