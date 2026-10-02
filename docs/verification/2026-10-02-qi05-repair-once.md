# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-02-quality-suite-v1`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：16；复用：0。

样本：16；人工复核待办：10。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 10 | 5 | 5 | 60% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 0% |
| ↳ fact_atom_team-filter | — | — | — | 0% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ priority_matches_expected | — | — | — | 83% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 83% |
| ↳ source_fact_present | — | — | — | 0% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 83% |
| refine | 5 | 3 | 2 | 60% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_current-sprint | — | — | — | 100% |
| ↳ fact_atom_defect-link | — | — | — | 100% |
| ↳ fact_atom_export | — | — | — | 100% |
| ↳ fact_atom_mail-key | — | — | — | 0% |
| ↳ fact_atom_mail-title | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_requirement-link | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 1 | 1 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ fact_atom_defect-link | — | — | — | 100% |
| ↳ fact_atom_requirement-link | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-02 | create | passed | — | pending |
| create-04 | create | passed | — | pending |
| create-08 | create | passed | — | pending |
| refine-03 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-09 | refine | passed | — | pending |
| refine-10 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-11 | refine | passed | — | pending |
| refine-18 | refine | passed | — | pending |
| split-18 | split | passed | — | pending |
| holdout-create-01 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-03 | create | passed | — | pending |
| holdout-create-04 | create | passed | — | pending |
| holdout-create-05 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-06 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-07 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-08 | create | quality_failed | requirement_count_matches_expected, type_matches_expected, priority_matches_expected | pending |
