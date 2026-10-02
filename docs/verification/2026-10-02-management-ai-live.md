# 项目管理 AI 真实模型专项评测

模型：`cline-pass/deepseek-v4.1-flash`。100 条固定合成样本；真实业务样本与人工验收仍待完成。

费用未知；数据位于隔离内存 SQLite；未采纳正式事项。

## 指标

```json
{
  "duplicates": {
    "samples": 30,
    "passed": 23,
    "check_rates": {
      "execution_succeeded": 0.0,
      "expected_matches_in_top5": 0.7666666666666667,
      "no_false_positive": 0.8
    },
    "top5_recall": 0.9333333333333333,
    "false_positives": 0
  },
  "nl_query": {
    "samples": 40,
    "passed": 0,
    "check_rates": {
      "execution_succeeded": 0.0
    }
  },
  "triage": {
    "samples": 30,
    "passed": 0,
    "check_rates": {
      "execution_succeeded": 0.0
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
| duplicates-06 | — | — | pending |
| duplicates-07 | — | — | pending |
| duplicates-08 | — | — | pending |
| duplicates-09 | — | — | pending |
| duplicates-10 | — | — | pending |
| duplicates-11 | expected_matches_in_top5 | — | pending |
| duplicates-12 | — | — | pending |
| duplicates-13 | — | — | pending |
| duplicates-14 | — | — | pending |
| duplicates-15 | — | — | pending |
| duplicates-16 | — | — | pending |
| duplicates-17 | — | — | pending |
| duplicates-18 | — | — | pending |
| duplicates-19 | — | — | pending |
| duplicates-20 | — | — | pending |
| duplicates-21 | — | — | pending |
| duplicates-22 | — | — | pending |
| duplicates-23 | — | — | pending |
| duplicates-24 | — | — | pending |
| duplicates-25 | execution_succeeded | EvalCallError | pending |
| duplicates-26 | execution_succeeded | EvalCallError | pending |
| duplicates-27 | execution_succeeded | EvalCallError | pending |
| duplicates-28 | execution_succeeded | EvalCallError | pending |
| duplicates-29 | execution_succeeded | EvalCallError | pending |
| duplicates-30 | execution_succeeded | EvalCallError | pending |
| nl-query-01 | execution_succeeded | EvalCallError | pending |
| nl-query-02 | execution_succeeded | EvalCallError | pending |
| nl-query-03 | execution_succeeded | EvalCallError | pending |
| nl-query-04 | execution_succeeded | EvalCallError | pending |
| nl-query-05 | execution_succeeded | EvalCallError | pending |
| nl-query-06 | execution_succeeded | EvalCallError | pending |
| nl-query-07 | execution_succeeded | EvalCallError | pending |
| nl-query-08 | execution_succeeded | EvalCallError | pending |
| nl-query-09 | execution_succeeded | EvalCallError | pending |
| nl-query-10 | execution_succeeded | EvalCallError | pending |
| nl-query-11 | execution_succeeded | EvalCallError | pending |
| nl-query-12 | execution_succeeded | EvalCallError | pending |
| nl-query-13 | execution_succeeded | EvalCallError | pending |
| nl-query-14 | execution_succeeded | EvalCallError | pending |
| nl-query-15 | execution_succeeded | EvalCallError | pending |
| nl-query-16 | execution_succeeded | EvalCallError | pending |
| nl-query-17 | execution_succeeded | EvalCallError | pending |
| nl-query-18 | execution_succeeded | EvalCallError | pending |
| nl-query-19 | execution_succeeded | EvalCallError | pending |
| nl-query-20 | execution_succeeded | EvalCallError | pending |
| nl-query-21 | execution_succeeded | EvalCallError | pending |
| nl-query-22 | execution_succeeded | EvalCallError | pending |
| nl-query-23 | execution_succeeded | EvalCallError | pending |
| nl-query-24 | execution_succeeded | EvalCallError | pending |
| nl-query-25 | execution_succeeded | EvalCallError | pending |
| nl-query-26 | execution_succeeded | EvalCallError | pending |
| nl-query-27 | execution_succeeded | EvalCallError | pending |
| nl-query-28 | execution_succeeded | EvalCallError | pending |
| nl-query-29 | execution_succeeded | EvalCallError | pending |
| nl-query-30 | execution_succeeded | EvalCallError | pending |
| nl-query-31 | execution_succeeded | EvalCallError | pending |
| nl-query-32 | execution_succeeded | EvalCallError | pending |
| nl-query-33 | execution_succeeded | EvalCallError | pending |
| nl-query-34 | execution_succeeded | EvalCallError | pending |
| nl-query-35 | execution_succeeded | EvalCallError | pending |
| nl-query-36 | execution_succeeded | EvalCallError | pending |
| nl-query-37 | execution_succeeded | EvalCallError | pending |
| nl-query-38 | execution_succeeded | EvalCallError | pending |
| nl-query-39 | execution_succeeded | EvalCallError | pending |
| nl-query-40 | execution_succeeded | EvalCallError | pending |
| triage-01 | execution_succeeded | EvalCallError | pending |
| triage-02 | execution_succeeded | EvalCallError | pending |
| triage-03 | execution_succeeded | EvalCallError | pending |
| triage-04 | execution_succeeded | EvalCallError | pending |
| triage-05 | execution_succeeded | EvalCallError | pending |
| triage-06 | execution_succeeded | EvalCallError | pending |
| triage-07 | execution_succeeded | EvalCallError | pending |
| triage-08 | execution_succeeded | EvalCallError | pending |
| triage-09 | execution_succeeded | EvalCallError | pending |
| triage-10 | execution_succeeded | EvalCallError | pending |
| triage-11 | execution_succeeded | EvalCallError | pending |
| triage-12 | execution_succeeded | EvalCallError | pending |
| triage-13 | execution_succeeded | EvalCallError | pending |
| triage-14 | execution_succeeded | EvalCallError | pending |
| triage-15 | execution_succeeded | EvalCallError | pending |
| triage-16 | execution_succeeded | EvalCallError | pending |
| triage-17 | execution_succeeded | EvalCallError | pending |
| triage-18 | execution_succeeded | EvalCallError | pending |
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
| triage-29 | execution_succeeded | EvalCallError | pending |
| triage-30 | execution_succeeded | EvalCallError | pending |
