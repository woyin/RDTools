# 2026-10-02 早期剩余工程验证（历史）

代码基线 af5e4d9 加本轮未提交工作区差异。完整命令 `bash docs/plans/2026-09-28-jira-replacement/verify-all.sh`，退出码 0，506 秒。

BE 3215 passed / 112 既有 skipped；覆盖率门禁 98 passed；真实 PostgreSQL 105 passed；前端单测 234 passed；E2E 29 passed；stub 64/64。

完整门禁运行期间追加了提示词细化与评分器回归，因而它不是冻结 SHA 的全量证据。最终提示版本（parse.v3/refine.v3/decompose.v5）另做定向检查：53 passed（3.32 秒），stub 64/64，Ruff 通过、Pyright 0 errors；最新语义定向调用与逐例复核见核心评测报告。产品执行边界未在追加细化中改变。

LIVE 默认 opt-in 跳过；真实模型质量独立执行指定 GLM 合成样本，不将默认不可用模型记为成功。原日志 `/tmp/rdtools-current-final-gates.log`。

```text
===== Summary
PASS  BE (250s)
PASS  BE-COV (6s)
PASS  COMPILE (1s)
PASS  TYPE (5s)
PASS  LINT (0s)
PASS  EVAL (1s)
PASS  MIG (5s)
PASS  PG (140s)
PASS  API (3s)
PASS  FE-LINT (5s)
PASS  FE-TEST (7s)
PASS  FE-TYPE (4s)
PASS  FE-BUILD (0s)
PASS  E2E (79s)
SKIP  LIVE (opt-in; use --live or --gates LIVE)
Elapsed: 506s
```

当前候选及最终门禁证据以 [开发交付入口](2026-10-02-development-handoff.md) 为准。此报告所述提示/测试计数仅用于当时输入。
