# 第 7 轮 报告草稿 502 复现与慢请求复测

模型：cline-pass/glm-5.3-flash；使用 .env，报告超时默认 60 秒，无任何超时环境覆盖。真实 ASGI 路径、隔离数据库。P50/P95 用 nearest-rank。

## 一、R6-R01 复现（修复前）

探针：`backend/evals/smoke/report_repro.py`（10 与 50 个可见事项的项目，日报 + 周报各 5 次真实调用）。
原始数据：`eval-artifacts/report-repro-before-20261005T082402-4a3b495b.json`

| 事项数 | 类型 | 成功 | 失败 | 失败原因 |
|---|---|---|---|---|
| 10 | daily | 1/5 | 4×502 | ai_invalid_project_report_narrative |
| 10 | weekly | 3/5 | 2×502 | 同上 |
| 50 | daily | 3/5 | 2×502 | 同上 |
| 50 | weekly | 1/5 | 4×502 | 同上 |

合计 12/20 次 502，耗时 9–23 秒（不是超时）。

### 根因

逐条读取失败样本捕获到的原始模型 JSON：JSON 合法、`work_item_ids` 全部落在
`references` 范围内、正文里**没有任何阿拉伯数字或真实计数**。唯一的共同触发
是中文措辞里的 CJK 数字字符：

- 「事项整体处于待办与进行中**两**种状态」
- 「覆盖需求与缺陷**两**类」
- 「进行中的事项多于待办事项」（**多**被旧正则豁免，但同类措辞）
- 「实际工时为**零**」

旧规则 `_NUMERIC_TEXT = re.compile(r"[0-9０-９〇零一二三四五六七八九十百千万亿两]")`
把「任何 CJK 数字字符」等同于「编造的数字」，因此把「两/一/零」的正常中文
用法一律判为编造，导致合法报告被 502 拒绝。这是校验规则与模型输出习惯不匹配，
不是输入数据组织问题（失败与成功请求发送的事项条数、字符数完全一致）。

## 二、修复后实测

### 校验语义化 + 输入瘦身

1. `backend/app/ai/report_drafts.py` 的 `_contains_metric(text)`：
   阿拉伯/全角数字 OR 连续两个以上数字（十二、三百、七十五）OR 数字接量词
   （三个、一项、三天、三小时）。仍拒绝真实计数（三个阻塞项、两位负责人、
   一条建议、零个阻塞、完成率 75%）；仅剥离 `两种/两类/两条` 这一高频惯用语。
2. 同一文件：prompt 里 `metrics` 附带的完整 activity 日志改为 `activity_summary`
   计数，原始事项列表只保留前 20 条作引用目标，并约束 summary 至多两句、
   三个列表各至多两条（输出体量控制，非放宽校验）。

### 复测结果

原始数据：`eval-artifacts/report-repro-after5-20261005T094842-0c1b88c0.json`（修复后，网关预热后测量）

| 事项数 | 类型 | 成功 | P50 | P95 |
|---|---|---|---|---|
| 10 | daily | 5/5 | 7.8s | 12.5s |
| 10 | weekly | 5/5 | 6.7s | 13.9s |
| 50 | daily | 5/5 | 3.6s | 4.8s |
| 50 | weekly | 5/5 | 3.2s | 7.2s |

修复前 12/20 → 修复后 20/20 成功，全部远低于 60 秒。

### 网关冷启动/不稳定（测量方法学说明）

`eval-artifacts/report-repro-after2/3/4` 三次运行出现「开头若干次请求恰好卡满
60 秒、随后全部 2.9–10 秒」的模式；同时段 `gateway_latency_control` 记录到
10/10 次 503 `auth_unavailable: no auth available`，`gateway_probe` 直接请求网关
也返回 503。判定为上游网关自身的冷启动/波动，与本产品改动无关，因此探针加入
预热请求后再测量，并在第 7 轮汇总中注明。

## 三、慢请求复测（R6-E02：10 与 50 事项规模）

探针：`backend/evals/smoke/latency_probe.py --counts 10 50`（报告草稿每日 + 一句话建单各 10 次，默认 60 秒超时）。
原始数据：`eval-artifacts/latency-after-r7b-20261005T100045-146f4bf3.json`

| 事项数 | 路径 | 成功 | 失败 | P50 | P95 |
|---|---|---|---|---|---|
| 10 | /ai/project-reports/drafts | 10/10 | 0 | 4.66s | 11.40s |
| 10 | /work-items/intake/drafts | 10/10 | 0 | 5.62s | 9.82s |
| 50 | /ai/project-reports/drafts | 10/10 | 0 | 4.00s | 8.73s |
| 50 | /work-items/intake/drafts | 10/10 | 0 | 4.58s | 11.66s |

提交 SHA：`e1e5de094aaf21182946b5beea0641facb790b0d`（R6-R01 修复提交，本轮 P50/P95 均在此提交上测得）。

## 四、第 6 轮性能证据补充（提交 SHA 与运行时间）

第 6 轮 `docs/verification/2026-10-05-ai-latency.md` 的数据产生于工作区状态，
其代码改动即提交 `66344ca75a9dba556cb8f84eff3b643747c2fbc7`
（"fix: bound AI generation and record real latency evidence"，
2026-10-05 11:10:48 +0800）。测量先于提交完成，工件写入时间与提交时间相邻：

| 工件 | 写入时间（本地） | 提交 |
|---|---|---|
| eval-artifacts/latency-before-20261005T022105-3a02695b.json | 2026-10-05 10:40:50 | 66344ca |
| eval-artifacts/gateway-latency-control-20261005T024144-ffb41d96.json | 2026-10-05 10:42:05 | 66344ca |
| eval-artifacts/latency-after-validated-20261005T030347-2a7f9613.json | 2026-10-05 11:08:51 | 66344ca |

上述三个工件已登记在 `docs/verification/raw-evidence-manifest.json`，id 为
`r6-latency-before-20261005T022105-3a02695b`、
`r6-gateway-latency-control-20261005T024144-ffb41d96`、
`r6-latency-after-validated-20261005T030347-2a7f9613`。
注意 manifest 中这三条记录的 `produced_by_commit_sha` 写的是
`eb6bd15d2c8805ea79cf3ad4eedd79b74c2fd08f`（当时并行的版本元数据提交），
而被测代码是 66344ca；以本表的 66344ca 为准。
