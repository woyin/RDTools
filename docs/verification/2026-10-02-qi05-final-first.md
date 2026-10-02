# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-02-quality-suite-v1`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：90；复用：0。

样本：92；人工复核待办：70。

| 功能 | 样本 | 产品契约检查通过（语义待复核） | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 30 | 15 | 15 | 53% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 94% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_after-drag | — | — | — | 0% |
| ↳ fact_atom_aggregation | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 100% |
| ↳ fact_atom_blocked-close | — | — | — | 100% |
| ↳ fact_atom_cancel | — | — | — | 100% |
| ↳ fact_atom_choice | — | — | — | 100% |
| ↳ fact_atom_comment | — | — | — | 100% |
| ↳ fact_atom_current-sprint | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_defect-link | — | — | — | 100% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_every-card | — | — | — | 100% |
| ↳ fact_atom_existing-key | — | — | — | 0% |
| ↳ fact_atom_export | — | — | — | 100% |
| ↳ fact_atom_mail-key | — | — | — | 100% |
| ↳ fact_atom_mail-title | — | — | — | 100% |
| ↳ fact_atom_notification | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_order | — | — | — | 100% |
| ↳ fact_atom_preview | — | — | — | 100% |
| ↳ fact_atom_priority | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 100% |
| ↳ fact_atom_reference | — | — | — | 100% |
| ↳ fact_atom_registered | — | — | — | 0% |
| ↳ fact_atom_remaining | — | — | — | 100% |
| ↳ fact_atom_requirement-link | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_specified | — | — | — | 100% |
| ↳ fact_atom_sprint | — | — | — | 100% |
| ↳ fact_atom_subscribe | — | — | — | 100% |
| ↳ fact_atom_team-filter | — | — | — | 0% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_trend | — | — | — | 100% |
| ↳ fact_atom_unauthorized | — | — | — | 100% |
| ↳ fact_atom_unfinished | — | — | — | 100% |
| ↳ fact_atom_unsubmitted | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ fact_atom_visible | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 0% |
| ↳ fact_atom_working-days | — | — | — | 100% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 94% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 100% |
| refine | 29 | 22 | 7 | 76% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_aggregation | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_available | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 0% |
| ↳ fact_atom_blocked-close | — | — | — | 100% |
| ↳ fact_atom_cancel | — | — | — | 100% |
| ↳ fact_atom_channel | — | — | — | 100% |
| ↳ fact_atom_comment | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_existing-key | — | — | — | 0% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_notification | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_preview | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 100% |
| ↳ fact_atom_recovery | — | — | — | 100% |
| ↳ fact_atom_reference | — | — | — | 100% |
| ↳ fact_atom_registered | — | — | — | 100% |
| ↳ fact_atom_remaining | — | — | — | 100% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 0% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_specified | — | — | — | 100% |
| ↳ fact_atom_sprint | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 100% |
| ↳ fact_atom_subscribe | — | — | — | 100% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_trend | — | — | — | 100% |
| ↳ fact_atom_unauthorized | — | — | — | 100% |
| ↳ fact_atom_unfinished | — | — | — | 100% |
| ↳ fact_atom_unsubmitted | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ fact_atom_visible | — | — | — | 100% |
| ↳ fact_atom_weekly | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 100% |
| ↳ fact_atom_working-days | — | — | — | 100% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 75% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 33 | 32 | 1 | 97% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 97% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ execution_succeeded | — | — | — | 0% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_after-drag | — | — | — | 100% |
| ↳ fact_atom_aggregation | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_available | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 100% |
| ↳ fact_atom_blocked-close | — | — | — | 100% |
| ↳ fact_atom_cancel | — | — | — | 100% |
| ↳ fact_atom_channel | — | — | — | 100% |
| ↳ fact_atom_choice | — | — | — | 0% |
| ↳ fact_atom_comment | — | — | — | 100% |
| ↳ fact_atom_completion-before | — | — | — | 100% |
| ↳ fact_atom_current-sprint | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_dependency | — | — | — | 0% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_error | — | — | — | 100% |
| ↳ fact_atom_every-card | — | — | — | 100% |
| ↳ fact_atom_existing-key | — | — | — | 100% |
| ↳ fact_atom_export | — | — | — | 100% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_mail-key | — | — | — | 100% |
| ↳ fact_atom_mail-title | — | — | — | 100% |
| ↳ fact_atom_notification | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 100% |
| ↳ fact_atom_order | — | — | — | 100% |
| ↳ fact_atom_preview | — | — | — | 100% |
| ↳ fact_atom_priority | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 100% |
| ↳ fact_atom_recovery | — | — | — | 100% |
| ↳ fact_atom_reference | — | — | — | 100% |
| ↳ fact_atom_registered | — | — | — | 100% |
| ↳ fact_atom_remaining | — | — | — | 100% |
| ↳ fact_atom_report | — | — | — | 100% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 0% |
| ↳ fact_atom_retain | — | — | — | 100% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_saving | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_specified | — | — | — | 100% |
| ↳ fact_atom_sprint | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 100% |
| ↳ fact_atom_subscribe | — | — | — | 100% |
| ↳ fact_atom_team-filter | — | — | — | 100% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_trend | — | — | — | 100% |
| ↳ fact_atom_unauthorized | — | — | — | 100% |
| ↳ fact_atom_unfinished | — | — | — | 100% |
| ↳ fact_atom_unsubmitted | — | — | — | 100% |
| ↳ fact_atom_validation | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ fact_atom_visible | — | — | — | 100% |
| ↳ fact_atom_weekly | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 100% |
| ↳ fact_atom_working-days | — | — | — | 100% |
| ↳ illegal_hierarchy_not_generated | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ refusal_explained_as_question | — | — | — | 100% |
| ↳ source_fact_present | — | — | — | 50% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-01 | create | generation_failed | execution_succeeded | not_applicable |
| create-02 | create | quality_failed | requirement_count_matches_expected | pending |
| create-03 | create | passed | — | pending |
| create-04 | create | generation_failed | execution_succeeded | not_applicable |
| create-05 | create | passed | — | pending |
| create-06 | create | passed | — | pending |
| create-07 | create | passed | — | pending |
| create-08 | create | generation_failed | execution_succeeded | not_applicable |
| create-09 | create | passed | — | pending |
| create-10 | create | passed | — | pending |
| create-11 | create | passed | — | pending |
| create-12 | create | passed | — | pending |
| create-13 | create | passed | — | pending |
| create-14 | create | passed | — | pending |
| create-15 | create | passed | — | pending |
| create-16 | create | generation_failed | execution_succeeded | not_applicable |
| create-17 | create | passed | — | pending |
| create-18 | create | passed | — | pending |
| create-19 | create | passed | — | pending |
| create-20 | create | passed | — | pending |
| refine-01 | refine | passed | — | pending |
| refine-02 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-03 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-04 | refine | passed | — | pending |
| refine-05 | refine | passed | — | pending |
| refine-06 | refine | passed | — | pending |
| refine-07 | refine | passed | — | pending |
| refine-08 | refine | passed | — | pending |
| refine-09 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-10 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-11 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-12 | refine | passed | — | pending |
| refine-13 | refine | passed | — | pending |
| refine-14 | refine | passed | — | pending |
| refine-15 | refine | passed | — | pending |
| refine-16 | refine | passed | — | pending |
| refine-17 | refine | passed | — | pending |
| refine-18 | refine | generation_failed | execution_succeeded | not_applicable |
| refine-19 | refine | passed | — | pending |
| refine-20 | refine | passed | — | pending |
| split-01 | split | passed | — | pending |
| split-02 | split | passed | — | pending |
| split-03 | split | passed | — | pending |
| split-04 | split | passed | — | pending |
| split-05 | split | passed | — | pending |
| split-06 | split | passed | — | pending |
| split-07 | split | passed | — | pending |
| split-08 | split | passed | — | pending |
| split-09 | split | passed | — | pending |
| split-10 | split | passed | — | pending |
| split-11 | split | passed | — | pending |
| split-12 | split | passed | — | pending |
| split-13 | split | passed | — | pending |
| split-14 | split | passed | — | pending |
| split-15 | split | passed | — | pending |
| split-16 | split | passed | — | pending |
| split-17 | split | passed | — | pending |
| split-18 | split | generation_failed | execution_succeeded | not_applicable |
| split-19 | split | passed | — | pending |
| split-20 | split | passed | — | pending |
| split-21 | split | passed | — | pending |
| split-22 | split | passed | — | pending |
| split-23 | split | passed | — | pending |
| split-24 | split | passed | — | pending |
| holdout-create-01 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-02 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-03 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-04 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-05 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-06 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-07 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-08 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-09 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-create-10 | create | generation_failed | execution_succeeded | not_applicable |
| holdout-refine-01 | refine | passed | — | pending |
| holdout-refine-02 | refine | passed | — | pending |
| holdout-refine-03 | refine | passed | — | pending |
| holdout-refine-04 | refine | passed | — | pending |
| holdout-refine-05 | refine | passed | — | pending |
| holdout-refine-06 | refine | passed | — | pending |
| holdout-refine-07 | refine | passed | — | pending |
| holdout-refine-08 | refine | generation_failed | execution_succeeded | not_applicable |
| holdout-refine-09 | refine | passed | — | pending |
| holdout-split-01 | split | passed | — | pending |
| holdout-split-02 | split | passed | — | pending |
| holdout-split-03 | split | passed | — | pending |
| holdout-split-04 | split | passed | — | pending |
| holdout-split-05 | split | passed | — | pending |
| holdout-split-06 | split | passed | — | pending |
| holdout-split-07 | split | passed | — | pending |
| holdout-split-08 | split | passed | — | pending |
| holdout-split-09 | split | passed | — | pending |
