# 需求 AI 功能评测

模式：`live`；模型：`cline-pass/deepseek-v4.1-flash`；数据集：`2026-10-01-v1`。

所有样本为合成数据。报告中的程序结构检查不代替人工语义审阅；费用保持未知。

样本：60；人工复核待办：11。

| 功能 | 样本 | 全部自动检查通过 | 失败 | 所有检查项通过率 |
|---|---:|---:|---:|---:|
| create | 20 | 7 | 13 | 35% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 35% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ priority_matches_expected | — | — | — | 50% |
| ↳ questions_preserved | — | — | — | 50% |
| ↳ requirement_count_matches_expected | — | — | — | 50% |
| ↳ source_fact_present | — | — | — | 50% |
| ↳ structured_intake_schema | — | — | — | 50% |
| ↳ type_matches_expected | — | — | — | 50% |
| refine | 20 | 0 | 20 | 0% |
| ↳ execution_succeeded | — | — | — | 0% |
| split | 20 | 0 | 20 | 0% |
| ↳ execution_succeeded | — | — | — | 0% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-01 | create | passed | — | pending |
| create-02 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| create-03 | create | passed | — | pending |
| create-04 | create | passed | — | pending |
| create-05 | create | passed | — | pending |
| create-06 | create | passed | — | pending |
| create-07 | create | passed | — | pending |
| create-08 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| create-09 | create | quality_failed | structured_intake_schema, requirement_count_matches_expected, type_matches_expected, priority_matches_expected, acceptance_criteria_has_observable_signal, source_fact_present, questions_preserved | pending |
| create-10 | create | passed | — | pending |
| create-11 | create | quality_failed | acceptance_criteria_has_observable_signal | pending |
| create-12 | create | quality_failed | execution_succeeded | not_applicable |
| create-13 | create | quality_failed | execution_succeeded | not_applicable |
| create-14 | create | quality_failed | execution_succeeded | not_applicable |
| create-15 | create | quality_failed | execution_succeeded | not_applicable |
| create-16 | create | quality_failed | execution_succeeded | not_applicable |
| create-17 | create | quality_failed | execution_succeeded | not_applicable |
| create-18 | create | quality_failed | execution_succeeded | not_applicable |
| create-19 | create | quality_failed | execution_succeeded | not_applicable |
| create-20 | create | quality_failed | execution_succeeded | not_applicable |
| refine-01 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-02 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-03 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-04 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-05 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-06 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-07 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-08 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-09 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-10 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-11 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-12 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-13 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-14 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-15 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-16 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-17 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-18 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-19 | refine | quality_failed | execution_succeeded | not_applicable |
| refine-20 | refine | quality_failed | execution_succeeded | not_applicable |
| split-01 | split | quality_failed | execution_succeeded | not_applicable |
| split-02 | split | quality_failed | execution_succeeded | not_applicable |
| split-03 | split | quality_failed | execution_succeeded | not_applicable |
| split-04 | split | quality_failed | execution_succeeded | not_applicable |
| split-05 | split | quality_failed | execution_succeeded | not_applicable |
| split-06 | split | quality_failed | execution_succeeded | not_applicable |
| split-07 | split | quality_failed | execution_succeeded | not_applicable |
| split-08 | split | quality_failed | execution_succeeded | not_applicable |
| split-09 | split | quality_failed | execution_succeeded | not_applicable |
| split-10 | split | quality_failed | execution_succeeded | not_applicable |
| split-11 | split | quality_failed | execution_succeeded | not_applicable |
| split-12 | split | quality_failed | execution_succeeded | not_applicable |
| split-13 | split | quality_failed | execution_succeeded | not_applicable |
| split-14 | split | quality_failed | execution_succeeded | not_applicable |
| split-15 | split | quality_failed | execution_succeeded | not_applicable |
| split-16 | split | quality_failed | execution_succeeded | not_applicable |
| split-17 | split | quality_failed | execution_succeeded | not_applicable |
| split-18 | split | quality_failed | execution_succeeded | not_applicable |
| split-19 | split | quality_failed | execution_succeeded | not_applicable |
| split-20 | split | quality_failed | execution_succeeded | not_applicable |
