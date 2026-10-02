# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`round2-frozen-v1`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：4；复用：0。

样本：4；人工复核待办：2。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 2 | 1 | 1 | 50% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_unit-1 | — | — | — | 0% |
| ↳ fact_atom_unit-2 | — | — | — | 0% |
| ↳ fact_atom_unit-3 | — | — | — | 0% |
| ↳ fact_atom_unit-4 | — | — | — | 0% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 2 | 1 | 1 | 50% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_after-drag | — | — | — | 100% |
| ↳ fact_atom_choice | — | — | — | 100% |
| ↳ fact_atom_order | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 0 | 0 | 0 | — |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| refine-04 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-10 | refine | passed | — | pending |
| round2-new-02 | create | generation_failed | execution_succeeded | not_applicable |
| round2-new-08 | create | passed | — | pending |
