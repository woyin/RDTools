# 项目管理 AI 真实模型专项评测

模型：`z.ai/glm-5.3-flash`。100 条固定合成样本；真实业务样本与人工验收仍待完成。

费用未知；数据位于隔离内存 SQLite；未采纳正式事项。

## 指标

```json
{
  "duplicates": {
    "samples": 30,
    "execution_completed": 14,
    "external_failures": 16,
    "passed": 14,
    "check_rates": {
      "execution_succeeded": 0.0,
      "expected_matches_in_top5": 0.4666666666666667,
      "no_false_positive": 0.4666666666666667
    },
    "top5_recall": 0.9333333333333333,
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
    "execution_completed": 30,
    "external_failures": 0,
    "passed": 24,
    "check_rates": {
      "owner_correct": 0.8,
      "owner_in_project": 0.8333333333333334,
      "priority_correct": 0.8333333333333334,
      "type_correct": 0.8333333333333334
    }
  }
}
```

## 逐例结果

| 样本 | 未通过检查 | 错误 | 人工审阅 |
|---|---|---|---|
| duplicates-01 | — | — | pending |
| duplicates-02 | — | — | pending |
| duplicates-03 | — | — | pending |
| duplicates-04 | — | — | pending |
| duplicates-05 | — | — | pending |
| duplicates-06 | execution_succeeded | HTTPException | pending |
| duplicates-07 | — | — | pending |
| duplicates-08 | — | — | pending |
| duplicates-09 | — | — | pending |
| duplicates-10 | — | — | pending |
| duplicates-11 | — | — | pending |
| duplicates-12 | — | — | pending |
| duplicates-13 | — | — | pending |
| duplicates-14 | — | — | pending |
| duplicates-15 | — | — | pending |
| duplicates-16 | execution_succeeded | HTTPException | pending |
| duplicates-17 | execution_succeeded | HTTPException | pending |
| duplicates-18 | execution_succeeded | HTTPException | pending |
| duplicates-19 | execution_succeeded | HTTPException | pending |
| duplicates-20 | execution_succeeded | HTTPException | pending |
| duplicates-21 | execution_succeeded | HTTPException | pending |
| duplicates-22 | execution_succeeded | HTTPException | pending |
| duplicates-23 | execution_succeeded | HTTPException | pending |
| duplicates-24 | execution_succeeded | HTTPException | pending |
| duplicates-25 | execution_succeeded | HTTPException | pending |
| duplicates-26 | execution_succeeded | HTTPException | pending |
| duplicates-27 | execution_succeeded | HTTPException | pending |
| duplicates-28 | execution_succeeded | HTTPException | pending |
| duplicates-29 | execution_succeeded | HTTPException | pending |
| duplicates-30 | execution_succeeded | HTTPException | pending |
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
| triage-01 | — | — | pending |
| triage-02 | — | — | pending |
| triage-03 | — | — | pending |
| triage-04 | — | — | pending |
| triage-05 | — | — | pending |
| triage-06 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-07 | — | — | pending |
| triage-08 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-09 | — | — | pending |
| triage-10 | — | — | pending |
| triage-11 | — | — | pending |
| triage-12 | — | — | pending |
| triage-13 | — | — | pending |
| triage-14 | — | — | pending |
| triage-15 | — | — | pending |
| triage-16 | — | — | pending |
| triage-17 | — | — | pending |
| triage-18 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-19 | — | — | pending |
| triage-20 | — | — | pending |
| triage-21 | owner_correct | — | pending |
| triage-22 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
| triage-23 | — | — | pending |
| triage-24 | — | — | pending |
| triage-25 | — | — | pending |
| triage-26 | — | — | pending |
| triage-27 | — | — | pending |
| triage-28 | — | — | pending |
| triage-29 | — | — | pending |
| triage-30 | type_correct, priority_correct, owner_correct, owner_in_project | — | pending |
