# 需求 AI 功能评测

模式：`live`；模型：`z.ai/glm-5.3-flash`；数据集：`2026-10-02-v4-fixed-semantic-atoms`。

所有样本为合成数据。事实原子命中仅是词汇必要条件，不证明否定、权限、位置或依赖方向正确；人工语义审阅仍待完成。费用保持未知。
冻结文件未变化：True；本轮调用：64；复用：0。

样本：64；人工复核待办：64。

| 功能 | 样本 | 全部自动检查通过 | 失败 | 结构有效率 |
|---|---:|---:|---:|---:|
| create | 20 | 5 | 15 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 90% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_after-drag | — | — | — | 100% |
| ↳ fact_atom_aggregation | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_available | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 100% |
| ↳ fact_atom_blocked-close | — | — | — | 100% |
| ↳ fact_atom_cancel | — | — | — | 100% |
| ↳ fact_atom_channel | — | — | — | 0% |
| ↳ fact_atom_choice | — | — | — | 0% |
| ↳ fact_atom_comment | — | — | — | 100% |
| ↳ fact_atom_current-sprint | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 100% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_defect-link | — | — | — | 100% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_every-card | — | — | — | 100% |
| ↳ fact_atom_existing-key | — | — | — | 100% |
| ↳ fact_atom_export | — | — | — | 100% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_mail-key | — | — | — | 0% |
| ↳ fact_atom_mail-title | — | — | — | 100% |
| ↳ fact_atom_notification | — | — | — | 100% |
| ↳ fact_atom_object | — | — | — | 75% |
| ↳ fact_atom_order | — | — | — | 100% |
| ↳ fact_atom_preview | — | — | — | 100% |
| ↳ fact_atom_priority | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 0% |
| ↳ fact_atom_recovery | — | — | — | 100% |
| ↳ fact_atom_reference | — | — | — | 100% |
| ↳ fact_atom_registered | — | — | — | 0% |
| ↳ fact_atom_remaining | — | — | — | 100% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 0% |
| ↳ fact_atom_requirement-link | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 50% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_specified | — | — | — | 0% |
| ↳ fact_atom_sprint | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 0% |
| ↳ fact_atom_subscribe | — | — | — | 100% |
| ↳ fact_atom_team-filter | — | — | — | 0% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_trend | — | — | — | 100% |
| ↳ fact_atom_unauthorized | — | — | — | 0% |
| ↳ fact_atom_unfinished | — | — | — | 100% |
| ↳ fact_atom_unsubmitted | — | — | — | 100% |
| ↳ fact_atom_view | — | — | — | 100% |
| ↳ fact_atom_visible | — | — | — | 67% |
| ↳ fact_atom_weekly | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 100% |
| ↳ fact_atom_working-days | — | — | — | 100% |
| ↳ priority_matches_expected | — | — | — | 100% |
| ↳ questions_preserved | — | — | — | 100% |
| ↳ requirement_count_matches_expected | — | — | — | 100% |
| ↳ structured_intake_schema | — | — | — | 100% |
| ↳ type_matches_expected | — | — | — | 90% |
| refine | 20 | 5 | 15 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 100% |
| ↳ fact_atom_actor | — | — | — | 20% |
| ↳ fact_atom_after-drag | — | — | — | 0% |
| ↳ fact_atom_aggregation | — | — | — | 0% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_available | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 100% |
| ↳ fact_atom_blocked-close | — | — | — | 0% |
| ↳ fact_atom_cancel | — | — | — | 0% |
| ↳ fact_atom_channel | — | — | — | 100% |
| ↳ fact_atom_choice | — | — | — | 0% |
| ↳ fact_atom_comment | — | — | — | 0% |
| ↳ fact_atom_current-sprint | — | — | — | 0% |
| ↳ fact_atom_cycle-marked | — | — | — | 0% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_defect-link | — | — | — | 0% |
| ↳ fact_atom_descending | — | — | — | 100% |
| ↳ fact_atom_every-card | — | — | — | 100% |
| ↳ fact_atom_existing-key | — | — | — | 0% |
| ↳ fact_atom_export | — | — | — | 0% |
| ↳ fact_atom_latest | — | — | — | 100% |
| ↳ fact_atom_mail-key | — | — | — | 0% |
| ↳ fact_atom_mail-title | — | — | — | 0% |
| ↳ fact_atom_notification | — | — | — | 0% |
| ↳ fact_atom_object | — | — | — | 25% |
| ↳ fact_atom_order | — | — | — | 0% |
| ↳ fact_atom_preview | — | — | — | 100% |
| ↳ fact_atom_priority | — | — | — | 100% |
| ↳ fact_atom_record | — | — | — | 100% |
| ↳ fact_atom_recovery | — | — | — | 100% |
| ↳ fact_atom_reference | — | — | — | 0% |
| ↳ fact_atom_registered | — | — | — | 0% |
| ↳ fact_atom_remaining | — | — | — | 0% |
| ↳ fact_atom_reproduction | — | — | — | 100% |
| ↳ fact_atom_required | — | — | — | 0% |
| ↳ fact_atom_requirement-link | — | — | — | 0% |
| ↳ fact_atom_retain | — | — | — | 0% |
| ↳ fact_atom_rules | — | — | — | 100% |
| ↳ fact_atom_sort | — | — | — | 100% |
| ↳ fact_atom_specified | — | — | — | 0% |
| ↳ fact_atom_sprint | — | — | — | 100% |
| ↳ fact_atom_state-time | — | — | — | 100% |
| ↳ fact_atom_subscribe | — | — | — | 0% |
| ↳ fact_atom_team-filter | — | — | — | 0% |
| ↳ fact_atom_time | — | — | — | 100% |
| ↳ fact_atom_trend | — | — | — | 0% |
| ↳ fact_atom_unauthorized | — | — | — | 0% |
| ↳ fact_atom_unfinished | — | — | — | 100% |
| ↳ fact_atom_unsubmitted | — | — | — | 0% |
| ↳ fact_atom_view | — | — | — | 50% |
| ↳ fact_atom_visible | — | — | — | 67% |
| ↳ fact_atom_weekly | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 0% |
| ↳ fact_atom_working-days | — | — | — | 0% |
| ↳ refinement_schema | — | — | — | 100% |
| ↳ uncertainty_is_separate | — | — | — | 100% |
| split | 24 | 15 | 9 | 100% |
| ↳ acceptance_criteria_has_observable_signal | — | — | — | 91% |
| ↳ child_count_matches_expected | — | — | — | 100% |
| ↳ decomposition_schema | — | — | — | 100% |
| ↳ fact_atom_actor | — | — | — | 100% |
| ↳ fact_atom_after-drag | — | — | — | 0% |
| ↳ fact_atom_aggregation | — | — | — | 100% |
| ↳ fact_atom_author | — | — | — | 100% |
| ↳ fact_atom_available | — | — | — | 100% |
| ↳ fact_atom_before-carryover | — | — | — | 100% |
| ↳ fact_atom_blocked-close | — | — | — | 100% |
| ↳ fact_atom_cancel | — | — | — | 100% |
| ↳ fact_atom_channel | — | — | — | 100% |
| ↳ fact_atom_choice | — | — | — | 100% |
| ↳ fact_atom_comment | — | — | — | 100% |
| ↳ fact_atom_completion-before | — | — | — | 100% |
| ↳ fact_atom_current-sprint | — | — | — | 100% |
| ↳ fact_atom_cycle-marked | — | — | — | 0% |
| ↳ fact_atom_cycle-save-blocked | — | — | — | 0% |
| ↳ fact_atom_defect-link | — | — | — | 100% |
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
| ↳ fact_atom_object | — | — | — | 75% |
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
| ↳ fact_atom_required | — | — | — | 100% |
| ↳ fact_atom_requirement-link | — | — | — | 100% |
| ↳ fact_atom_retain | — | — | — | 50% |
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
| ↳ fact_atom_validation | — | — | — | 0% |
| ↳ fact_atom_view | — | — | — | 88% |
| ↳ fact_atom_visible | — | — | — | 100% |
| ↳ fact_atom_weekly | — | — | — | 100% |
| ↳ fact_atom_workflow | — | — | — | 0% |
| ↳ fact_atom_working-days | — | — | — | 100% |
| ↳ illegal_hierarchy_not_generated | — | — | — | 100% |
| ↳ legal_children_and_dependencies | — | — | — | 100% |
| ↳ refusal_explained_as_question | — | — | — | 100% |
| ↳ uncertain_estimate_is_null | — | — | — | 100% |

## 逐例结果

| 样本 | 功能 | 结果 | 未通过检查 | 人工审阅 |
|---|---|---|---|---|
| create-01 | create | quality_failed | fact_atom_channel | pending |
| create-02 | create | quality_failed | fact_atom_team-filter | pending |
| create-03 | create | passed | — | pending |
| create-04 | create | quality_failed | fact_atom_state-time, fact_atom_retain | pending |
| create-05 | create | quality_failed | fact_atom_object | pending |
| create-06 | create | quality_failed | type_matches_expected | pending |
| create-07 | create | passed | — | pending |
| create-08 | create | quality_failed | fact_atom_required | pending |
| create-09 | create | passed | — | pending |
| create-10 | create | quality_failed | fact_atom_choice | pending |
| create-11 | create | quality_failed | fact_atom_mail-key | pending |
| create-12 | create | quality_failed | fact_atom_specified | pending |
| create-13 | create | quality_failed | fact_atom_registered | pending |
| create-14 | create | quality_failed | fact_atom_unauthorized | pending |
| create-15 | create | quality_failed | fact_atom_cycle-save-blocked | pending |
| create-16 | create | quality_failed | acceptance_criteria_has_observable_signal, fact_atom_visible | pending |
| create-17 | create | quality_failed | acceptance_criteria_has_observable_signal, fact_atom_record | pending |
| create-18 | create | quality_failed | type_matches_expected | pending |
| create-19 | create | passed | — | pending |
| create-20 | create | passed | — | pending |
| refine-01 | refine | passed | — | pending |
| refine-02 | refine | quality_failed | fact_atom_actor, fact_atom_team-filter, fact_atom_object | pending |
| refine-03 | refine | quality_failed | fact_atom_view | pending |
| refine-04 | refine | quality_failed | fact_atom_retain | pending |
| refine-05 | refine | passed | — | pending |
| refine-06 | refine | quality_failed | fact_atom_actor, fact_atom_unsubmitted, fact_atom_object, fact_atom_cancel | pending |
| refine-07 | refine | quality_failed | fact_atom_view, fact_atom_remaining, fact_atom_trend, fact_atom_visible | pending |
| refine-08 | refine | quality_failed | fact_atom_required | pending |
| refine-09 | refine | quality_failed | fact_atom_actor, fact_atom_current-sprint, fact_atom_object, fact_atom_export | pending |
| refine-10 | refine | quality_failed | fact_atom_view, fact_atom_after-drag, fact_atom_choice, fact_atom_order, fact_atom_retain | pending |
| refine-11 | refine | quality_failed | fact_atom_mail-key, fact_atom_mail-title | pending |
| refine-12 | refine | quality_failed | fact_atom_actor, fact_atom_subscribe, fact_atom_specified, fact_atom_notification | pending |
| refine-13 | refine | quality_failed | fact_atom_view, fact_atom_working-days, fact_atom_registered, fact_atom_aggregation | pending |
| refine-14 | refine | quality_failed | fact_atom_workflow, fact_atom_unauthorized, fact_atom_blocked-close | pending |
| refine-15 | refine | quality_failed | fact_atom_cycle-marked, fact_atom_cycle-save-blocked | pending |
| refine-16 | refine | passed | — | pending |
| refine-17 | refine | passed | — | pending |
| refine-18 | refine | quality_failed | fact_atom_requirement-link, fact_atom_defect-link | pending |
| refine-19 | refine | passed | — | pending |
| refine-20 | refine | quality_failed | fact_atom_comment, fact_atom_existing-key, fact_atom_reference | pending |
| split-01 | split | passed | — | pending |
| split-02 | split | passed | — | pending |
| split-03 | split | passed | — | pending |
| split-04 | split | quality_failed | fact_atom_retain | pending |
| split-05 | split | quality_failed | fact_atom_object | pending |
| split-06 | split | passed | — | pending |
| split-07 | split | passed | — | pending |
| split-08 | split | passed | — | pending |
| split-09 | split | passed | — | pending |
| split-10 | split | quality_failed | fact_atom_after-drag | pending |
| split-11 | split | passed | — | pending |
| split-12 | split | passed | — | pending |
| split-13 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-14 | split | quality_failed | fact_atom_workflow | pending |
| split-15 | split | quality_failed | fact_atom_cycle-marked, fact_atom_cycle-save-blocked | pending |
| split-16 | split | quality_failed | acceptance_criteria_has_observable_signal | pending |
| split-17 | split | quality_failed | fact_atom_view | pending |
| split-18 | split | passed | — | pending |
| split-19 | split | passed | — | pending |
| split-20 | split | passed | — | pending |
| split-21 | split | passed | — | pending |
| split-22 | split | passed | — | pending |
| split-23 | split | quality_failed | fact_atom_validation, fact_atom_dependency | pending |
| split-24 | split | passed | — | pending |
