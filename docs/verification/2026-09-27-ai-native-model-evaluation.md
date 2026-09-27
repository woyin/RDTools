# 2026-09-27 真实模型评测尝试

已配置可重复评测入口，并用 `.env` 指定的 `cline-pass/deepseek-v4.1-flash` 发起真实请求。首轮 7 个用例 × 3 次 = 21 次全部属于上游调用失败，没有可用于评价业务质量的样本。不能据此声称模型质量为零或已经通过 AI Native 验收。

## 配置与诊断事实

- 模型端点 host：`gateway.example.invalid`，使用 OpenAI-compatible chat completion；API Key 从本地 `.env` 读取，未写入报告。
- `/models` 返回 200，包含配置模型；鉴权至少能够列出模型。
- 两次 SDK 连通性检查分别使用 64/1024 输出 token，遇到 `TypeError`；一次直接协议探测返回 500、`empty response content`。
- 后续直接协议探测有一次返回 200，正文的 `data.choices[0].message.content` 为 `OK`。这是一次连通成功，不能当作业务用例通过。它暴露了 CPA 包装与原 Provider 不兼容的问题。
- 已以失败回归用例复现包装响应问题，再让 Provider 校验并读取 `data` 中的标准 completion；显式 `success=false` 不被接受。非流式调用明确传 `stream=false`。
- 21 次基准运行仍全部得到 HTTP 500/503。随后相同需求的对照探测：省略 stream 返回 500、`empty response content`；显式 `stream=false` 返回 503、`auth_unavailable`，错误说明无可用上游认证。因此仅修正客户端封装不能证实该路由已恢复可用。

合计发起 27 次非流式 completion 请求（21 次基准 + 6 次连通/协议探测），另有一次模型列表请求。探测不混入质量统计，不自动切换模型。探测与失败请求可能产生无法查询的计费，费用仍未知。

## 首轮基准证据

原始脱敏 [JSON 报告](reports/2026-09-27-cpa-baseline.json) 已归档；本地原始 JSON/Markdown 位于 `backend/evals/results/2026-09-27-cpa-baseline.*`。

| 指标 | 观察结果 |
|---|---|
| 时间 | 2026-09-27 07:35:06–07:35:21，Asia/Singapore |
| 计划 / 留存 trial | 21 / 21 |
| 成功 / 业务质量失败 | 0 / 0 |
| 上游调用失败 / 未评估业务质量 | 21 / 21（HTTP 500 一次，503 二十次） |
| 可用调用质量通过率 | 未知（没有可用样本） |
| 用量已知 / 未知调用 | 0 / 21 |
| 总费用 | 未知，未把缺失 usage 当作零成本 |
| 调用延迟 P50 / P95 | 0.1361 / 0.1541 秒；这是失败响应延迟，不是模型推理性能 |
| SDK 自动重试 | 0 |
| 每次输出上限 / 调用上限 | 2,048 token / 21 次 |
| 退出码 | 2，上游错误 |

这份报告的 `sources.fingerprint` 为 `4dcc11c0ec33f6de5984f6b6d9b7457f517f29e488da77e53e2555d315efdf5e`，记录的是当时工作区版本。随后补充了异常输出保护、显式 stream 参数及未评估 forbidden 的展示修正；旧报告没有覆写，也不冒充这些后续修改的真实模型验收。

旧报告个别失败 trial 的 `verdict.forbidden_violations` 来自静态 fallback 的条件检查，不是模型行为；该轮 summary 已排除它们。当前 runner 进一步把此类 trial 标 `evaluated=false` 并清空禁止行为计数，防止单条记录被误读。真实业务质量仍待路由恢复后完整重跑，不从一次 `OK` 推断可用率。

## 当前实现与验证范围

已新增 15 条默认离线回归，覆盖配置、凭据脱敏、实际 Provider HTTP 边界、CPA 包装、usage 记录、超时、预算、429 无隐藏重试、错误业务结果、schema 异常、runtime 审批暂停、报告保存与命令 opt-in。与既有 OpenAI Provider 测试合跑：21 passed（0.56 秒）。Pyright 覆盖 `app scripts evals`，0 errors / 0 warnings；Ruff、编译和 diff 空白检查通过。

完整后端回归：2614 passed、42 skipped、1 warning（203.19 秒）。42 项跳过为未设置 PG URL 时的 PostgreSQL 套件，不计为本轮通过。该全量结束后仅修改了评测 runner 对未评估 forbidden 的展示，已由前述 21 项定向组合重新验证；生产 Provider 未在全量后修改。

全量日志中 `test_project_run_hidden_from_non_member` 阶段出现一条 aiosqlite 线程在事件循环关闭后提交结果的 warning；它不在新评测测试里，不能宣称无警告。该文件的定向复核结果另见下方补充。上一轮 R04 的 42 项 PG 通过属于继承证据；本轮仅对共享 Provider 相关的实际 worker 进程测试追加复核。

复跑命令、用例范围和限额见 [评测指南](eval-dataset.md)。本次完成 AN-V04 的前置评测设施及一次真实调用记录，尚未满足其完整 PO/QA/review/context、成本归因和真实生产交付依赖；AN-V04 继续保留 `todo`，既有 9/56 verified 不变。

本轮实际 PostgreSQL + worker 子进程退出检查：2 passed（4.29 秒），验证真实 HTTP Provider 在排空/超时退出过程中的兼容性；没有将继承的完整 42 项结果重新标成本轮全量执行。

运行范围授权文件单独复核：4 passed、1 warning（0.57 秒），同一 aiosqlite 线程清理警告可独立复现，仍待原异步运行测试的生命周期清理修正。本次未改动该文件或将警告屏蔽。

## 用户要求重试（2026-09-27）

从同一 `.env` 再次运行限额 1 次的真实模型冒烟：`uv run --frozen python -m evals.runner --live --env-file ../.env --trials 1 --max-calls 1 --max-output-tokens 256 --timeout-seconds 30`。唯一实际请求在 30 秒超时；PO-001 标为 `provider_error`，其余 6 条因调用上限标为 `limited`。7 条都未评估业务质量，usage 与费用未知；报告保存在被 Git 忽略的 `backend/evals/results/retry-20260927-r07.json` 和 `.md`。该结果没有替代原 21 次基准，也没有切换模型或重试隐藏请求。

## 2026-09-28 单轮复测

按本轮请求再以 `.env` 当前模型运行 7 个合成案例各 1 次，限制总请求 7 次、输出 1,024 token、超时 45 秒。7 次均收到上游错误（观察到 HTTP 500/503；安全分类包含 `empty_response_content`、`auth_unavailable`），没有可评估的模型输出；usage 与费用未知。脱敏报告归档在 [2026-09-28 单轮报告](reports/2026-09-28-ai-native-live-7.json)。前一日的完整基准和单次重试也出现相同上游问题，因此不继续重复发送请求；这不是模型质量结果，也不改变 AN-V04 的 `todo` 状态。
