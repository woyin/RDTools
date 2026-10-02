# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`round2-frozen-v1`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：2；复用：0。

样本：2；人工复核待办：2。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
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
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 0 | 0 | 0 | — |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| refine-04 | refine | passed | — | pending |
| round2-new-02 | create | passed | — | pending |
