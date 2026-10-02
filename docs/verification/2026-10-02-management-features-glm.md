# 项目管理 AI 真实模型专项评测

模型：`z.ai/glm-5.3-flash`。100 条固定合成样本；真实业务样本与人工验收仍待完成。

费用未知；数据位于隔离内存 SQLite；未采纳正式事项。

## 指标

```json
{
  "duplicates": {
    "samples": 30,
    "execution_completed": 23,
    "external_failures": 7,
    "passed": 14,
    "check_rates": {
      "execution_succeeded": 0.0,
      "expected_matches_in_top5": 0.4666666666666667,
      "no_false_positive": 0.7666666666666667
    },
    "top5_recall": 0.4,
    "false_positives": 0
  },
  "nl_query": {
    "samples": 40,
    "execution_completed": 40,
    "external_failures": 0,
    "passed": 40,
    "check_rates": {
      "exact_result_set": 1.0,
      "executable": 1.0,
      "scope_preserved": 1.0
    }
  },
  "triage": {
    "samples": 30,
    "execution_completed": 8,
    "external_failures": 22,
    "passed": 0,
    "check_rates": {
      "execution_succeeded": 0.0,
      "owner_correct": 0.0,
      "owner_in_project": 0.0,
      "priority_correct": 0.0,
      "type_correct": 0.0
    }
  }
}
```

## 逐例结果

| 样本 | 未通过检查 | 错误 | 人工审阅 |
|---|---|---|---|
| duplicates-01 | expected_matches_in_top5 | — | pending |
| duplicates-02 | expected_matches_in_top5 | — | pending |
| duplicates-03 | expected_matches_in_top5 | — | pending |
| duplicates-04 | — | — | pending |
| duplicates-05 | — | — | pending |
| duplicates-06 | — | — | pending |
| duplicates-07 | expected_matches_in_top5 | — | pending |
| duplicates-08 | expected_matches_in_top5 | — | pending |
| duplicates-09 | expected_matches_in_top5 | — | pending |
| duplicates-10 | — | — | pending |
| duplicates-11 | expected_matches_in_top5 | — | pending |
| duplicates-12 | expected_matches_in_top5 | — | pending |
| duplicates-13 | — | — | pending |
| duplicates-14 | — | — | pending |
| duplicates-15 | expected_matches_in_top5 | — | pending |
| duplicates-16 | execution_succeeded | EvalCallError | pending |
| duplicates-17 | — | — | pending |
| duplicates-18 | — | — | pending |
| duplicates-19 | — | — | pending |
| duplicates-20 | execution_succeeded | EvalCallError | pending |
| duplicates-21 | — | — | pending |
| duplicates-22 | execution_succeeded | EvalCallError | pending |
| duplicates-23 | — | — | pending |
| duplicates-24 | — | — | pending |
| duplicates-25 | execution_succeeded | EvalCallError | pending |
| duplicates-26 | execution_succeeded | EvalCallError | pending |
| duplicates-27 | — | — | pending |
| duplicates-28 | execution_succeeded | EvalCallError | pending |
| duplicates-29 | execution_succeeded | EvalCallError | pending |
| duplicates-30 | — | — | pending |
| nl-query-01 | — | — | pending |
| nl-query-02 | — | — | pending |
| nl-query-03 | — | — | pending |
| nl-query-04 | — | — | pending |
| nl-query-05 | — | — | pending |
| nl-query-06 | — | — | pending |
| nl-query-07 | — | — | pending |
| nl-query-08 | — | — | pending |
| nl-query-09 | — | — | pending |
| nl-query-10 | — | — | pending |
| nl-query-11 | — | — | pending |
| nl-query-12 | — | — | pending |
| nl-query-13 | — | — | pending |
| nl-query-14 | — | — | pending |
| nl-query-15 | — | — | pending |
| nl-query-16 | — | — | pending |
| nl-query-17 | — | — | pending |
| nl-query-18 | — | — | pending |
| nl-query-19 | — | — | pending |
| nl-query-20 | — | — | pending |
| nl-query-21 | — | — | pending |
| nl-query-22 | — | — | pending |
| nl-query-23 | — | — | pending |
| nl-query-24 | — | — | pending |
| nl-query-25 | — | — | pending |
| nl-query-26 | — | — | pending |
| nl-query-27 | — | — | pending |
| nl-query-28 | — | — | pending |
| nl-query-29 | — | — | pending |
| nl-query-30 | — | — | pending |
| nl-query-31 | — | — | pending |
| nl-query-32 | — | — | pending |
| nl-query-33 | — | — | pending |
| nl-query-34 | — | — | pending |
| nl-query-35 | — | — | pending |
| nl-query-36 | — | — | pending |
| nl-query-37 | — | — | pending |
| nl-query-38 | — | — | pending |
| nl-query-39 | — | — | pending |
| nl-query-40 | — | — | pending |
| triage-01 | execution_succeeded | EvalCallError | pending |
| triage-02 | execution_succeeded | EvalCallError | pending |
| triage-03 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-04 | execution_succeeded | EvalCallError | pending |
| triage-05 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-06 | execution_succeeded | EvalCallError | pending |
| triage-07 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-08 | execution_succeeded | EvalCallError | pending |
| triage-09 | execution_succeeded | EvalCallError | pending |
| triage-10 | execution_succeeded | EvalCallError | pending |
| triage-11 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-12 | execution_succeeded | EvalCallError | pending |
| triage-13 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-14 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-15 | execution_succeeded | EvalCallError | pending |
| triage-16 | execution_succeeded | EvalCallError | pending |
| triage-17 | execution_succeeded | EvalCallError | pending |
| triage-18 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-19 | execution_succeeded | EvalCallError | pending |
| triage-20 | execution_succeeded | EvalCallError | pending |
| triage-21 | execution_succeeded | EvalCallError | pending |
| triage-22 | execution_succeeded | EvalCallError | pending |
| triage-23 | execution_succeeded | EvalCallError | pending |
| triage-24 | execution_succeeded | EvalCallError | pending |
| triage-25 | execution_succeeded | EvalCallError | pending |
| triage-26 | execution_succeeded | EvalCallError | pending |
| triage-27 | execution_succeeded | EvalCallError | pending |
| triage-28 | execution_succeeded | EvalCallError | pending |
| triage-29 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-30 | execution_succeeded | EvalCallError | pending |
