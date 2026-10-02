# 需求 AI 功能评测

模式：`replay`；模型：`z.ai/glm-5.3-flash`；数据集：`round2-frozen-v1`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：0；复用：0。

样本：20；人工复核待办：16。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 9 | 7 | 2 | 78% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 86% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 14% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 8 | 6 | 2 | 75% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 83% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_every-card | — | — | — | 0% |
| ↳ fact_atom_priority | — | — | — | 100% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 0% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ fact_atom_visible | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 3 | 3 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 67% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 50% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| refine-03 | refine | passed | — | pending |
| refine-04 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-08 | refine | passed | — | pending |
| refine-10 | refine | generation_failed | execution_succeeded | not_applicable |
| split-05 | split | passed | — | pending |
| holdout-create-01 | create | passed | — | pending |
| holdout-create-03 | create | passed | — | pending |
| holdout-create-05 | create | passed | — | pending |
| holdout-create-06 | create | passed | — | pending |
| holdout-create-07 | create | passed | — | pending |
| holdout-create-08 | create | passed | — | pending |
| holdout-refine-08 | refine | passed | — | pending |
| round2-new-01 | create | passed | — | pending |
| round2-new-02 | create | generation_failed | execution_succeeded | not_applicable |
| round2-new-03 | refine | passed | — | pending |
| round2-new-04 | refine | passed | — | pending |
| round2-new-05 | refine | passed | — | pending |
| round2-new-06 | split | passed | — | pending |
| round2-new-07 | split | passed | — | pending |
| round2-new-08 | create | generation_failed | execution_succeeded | not_applicable |
