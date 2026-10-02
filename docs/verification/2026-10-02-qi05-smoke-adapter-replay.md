# 需求 AI 功能评测

模式：`replay`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-02-v4-fixed-semantic-atoms`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：0；复用：0。

样本：8；人工复核待办：8。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 3 | 3 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 2 | 2 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_channel | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_recovery | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 3 | 3 | 0 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ fact_atom_after-drag | — | — | — | 0% |
| ↳ fact_atom_choice | — | — | — | 0% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_error | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_order | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_saving | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-04 | create | passed | — | pending |
| create-15 | create | passed | — | pending |
| create-17 | create | passed | — | pending |
| refine-01 | refine | passed | — | pending |
| refine-15 | refine | passed | — | pending |
| split-05 | split | passed | — | pending |
| split-10 | split | passed | — | pending |
| split-22 | split | passed | — | pending |
