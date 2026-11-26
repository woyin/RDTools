# AI 质量评测（历史基线与现行验证说明）

> **现行状态提示（2026-11-20）**：本页记录了 `2026-10-02` 历史 Python `evals.features.runner` 时期的 64/92 例质量评测方法与基线数据。Python `backend/` 目录已于全量 Go 迁移收官时移除；当前 Go 容器化真实模型端到端冒烟脚本为 `docs/ops/full-go/verify-live-ai.mjs`，最新真实模型容器实测与外部边界见 [final-acceptance.md](plans/2026-11-18-full-go/final-acceptance.md)。

产品负责人于 2026-10-02 确认使用合成样本。真实模型、合成输入、离线 stub 和团队实际使用是不同证据；评测报告不等同于验收人签署。

## 当前质量提升开发

最新以[第三轮定向续做](verification/2026-10-02-q3-development.md)及[逐例复核](verification/2026-10-02-q3-semantic-review.md)为准。parse.v9/refine.v8/decompose.v11、生成修订4、存储v2；原字段别名只在唯一来源及原值严格相同时适配，无损留证。新调用14：首次12实际8/12，当前源码相同首次响应重放12/12结构、9/12结构及语义；独立复用第二轮保存首次响应的修复2/2，不能混入本轮首次分子。

本轮103项定向回归与五项所选门禁通过，需求AI浏览器5项本轮执行。必填结果、自证排序前提及未确认放行结论的描述传播仍有残差；P95 43.412秒，不扩大到104例数据集。输入与审阅要求预登记，4个新场景已用，不能再称未见。没有本轮完整全部门禁宣称。历史原始证据现由 [`raw-evidence-manifest.json`](verification/raw-evidence-manifest.json) 条目索引，不再链接 Git 中的原始输出。

## 第二轮质量提升历史

该轮以[第二轮开发记录](verification/2026-10-02-q2-development.md)与[逐例复核](verification/2026-10-02-q2-semantic-review.md)为准。parse.v8/refine.v7/decompose.v10各用唯一schema，可信来源单元与业务/字段/控制/撤回背景分离；存储仍为v2、内部修订3。模型GLM/low、预算24，首次20次与修复4次独立记录；最终守卫下首次16/20，修复后18/20契约与13/20契约及语义通过。定向12例首次10/12未达11/12建议门槛，没有追加92全量。新8例已使用，后续不再称未见。

原首次18/20与补齐守卫后的16/20零调用重放分开，不能用宽边界的8/8新样本成绩代表当前候选。最后精确修复反馈仅有程序回归，未追加模型验证。实际SHA/文件/测试、冻结报告、预算及已知残差均在交付入口。

## 第一轮质量提升历史

该轮实现与证据以[AI质量提升开发记录](verification/2026-10-02-ai-quality-development.md)为准。v2协议将事实引用、逐条确定性、程序硬规则与最多一次修复接入既有草稿流程。词匹配仅为诊断；产品契约、原模型硬规则、程序处理后结果及输出绑定语义审阅分开报告。空澄清列表不是机械失败；有缺口时仍需检查具体问题，重复已知问题不获加分。

第一轮开发已完成：92例首次实际契约通过69/92，当前适配器重放74/92，加入16次有限修复后83/92；语义和契约同时通过67/92。原报告与[逐例开发复核](verification/2026-10-02-qi05-semantic-review.md)分开保存，不宣称质量全面提升。总新调用114次，无额外全批补测。

原64已用于提示优化，只称开发回归；新增28在首次调用前冻结，现已用于修复，后续不能再称未见样本。以下是可复现命令，不是继续调用模型的授权。从backend目录运行：

```sh
uv run python -m evals.features.runner --mode live --include-heldout --repair once --reasoning-effort low --max-calls 184 --max-output-tokens 4096 --output ../eval-artifacts/新首次报告
```

`--include-heldout`选择冻结核心92例（默认开发集64例加28例holdout）；`--case-ids`用于小批且报告保留完整数据集哈希。`--repair once`仅对明确内容校验失败最多自动修复一次；首次候选、契约结果、修复后结果、逐例语义理由和用量分别记录，不能以词汇诊断失败触发重试。报告拒绝覆盖。所有实时报告的模型只由 `app.core.config.Settings` 读取 `.env`，不提供 `--model` 或 `--env-file` 覆盖。

下面为此前交付及历史结果，不能自动视为当前v2候选的质量或门禁结论。

## 需求创建、完善、拆分

从 backend 目录执行：

```sh
uv run python -m evals.features.runner --mode stub
uv run python -m evals.features.runner --mode live --include-heldout --repair once --max-calls 184 --max-output-tokens 4096 --output ../eval-artifacts/新报告名称
```

第一条命令是 stub 契约回归：按期望值构造输出，只检查契约与程序逻辑，不衡量真实模型质量；第二条才调用真实模型。

固定 64 个样本：创建 20、完善 20、拆分 24（含模糊需求、缺陷、显式依赖和非法层级）。使用生产需求服务和提示词，记录字段级检查、逐例输出、模型、提示内容哈希、用量、延迟及脱敏错误分类。报告拒绝覆盖历史文件。连续 3 次 auth_unavailable 后停止外部调用，保留所有样本行并明确未执行原因；不将未执行样本算成模型质量通过。

原始形状的评分与字段约束分别检查。当前runner的structural_validity_rate统计实际返回投影的结构有效率；被产品守卫拒绝的候选不计有效输出，不据此断言原始模型JSON形状无效。原始候选和具体拒绝原因另存。词汇规则只能辅助检查验收标准和事实保留；同义改写、编造、信息忠实度仍需逐例审阅。开发 Agent 的复核不能替代验收人的判断。

## 查重、自然语言查询、分诊

```sh
uv run python -m evals.management.runner --output ../eval-artifacts/新专项报告名称
```

固定 100 个合成样本：30 个查重（15 个重复、15 个非重复）、40 个自然语言查询、30 个分诊。使用隔离内存 SQLite，不连接正式数据库。查重报告 top-5 召回和误报；自然语言查询调用实际搜索路由，使用生产解析器/编译器比较固定库的完整结果集并放置跨项目同内容事项；分诊检查类型、优先级和项目成员负责人。

当前样本包含明确类型、优先级、分派信息，以及简单筛选组合，属于可重复的基础能力评测，不能推断复杂业务场景的准确率。自然语言查询目标为可执行率 ≥95%、完整结果集一致率 ≥80%；其他功能报告实际指标，不编造新的验收阈值。

报告同时保存输入、期望、输出、用量、错误、数据集哈希和提示哈希，费用没有已核实的网关定价时保持未知。模型异常与质量不符合应分别解释。新版工具同样在连续授权失败后停止外部调用。

## 模型与环境

所有实时评测通过 app.core.config.Settings 读取运行时 .env；禁止按命令行覆盖模型，报告必须记录 Settings 实际模型。

本轮指定模型为 `cline-pass/glm-5.3-flash`；历史批次模型及网关结果保留在原始证据清单中，不作为当前配置或本轮结果。

## 本轮 2026-10-04 全量真实模型评测

92 例核心需求与 100 例管理类完整批次、拒绝清单、P50/P95、token 用量及逐例语义理由见[本轮人读报告](ai-quality-live-evaluation.md)。该报告明确区分程序契约与有限规则语义评估，原始模型输出仍在 Git 忽略的 `eval-artifacts/`。服务端报告模型为 `z-ai/glm-5.3-flash`，与 Settings 配置名 `cline-pass/glm-5.3-flash` 不同；人工/团队验收仍 pending。

## 审阅与试运行

每例核对输入事实、建议中的事实/假设/问题、类型/优先级/数量、层级/依赖、可测试性及严重编造。保留失败清单，不只看总通过率。程序边界另由后端与浏览器回归验证；模型报告只作为 [团队试运行](project-trial-runbook.md) 的输入。

## 本轮模型选择与故障处理

历史批次曾使用其他 GLM 模型；本轮评测与本机试运行只能使用 `.env` 的 `cline-pass/glm-5.3-flash`。结构化服务显式请求 `response_format=json_object`；支持 GLM 5.3 的结构化路径采用 `reasoning_effort=low`。历史延迟仅作为历史记录，不冒充本轮测量。

解析器只接受 JSON 或完整单个 JSON 围栏；不接受夹带解释、截断或无效 JSON。查重格式错误返回 502，不伪装成“无重复”。管理评测首轮查重 29/30，1 次 JSON 后夹带说明被拒绝；单例重试后 30/30，top-5 召回 100%、误报 0。自然语言查询 40/40 可执行且结果完全一致；分诊 30/30 的类型、优先级、负责人正确。复用和重试来源逐例记录，不能称为全部首次成功。

`--replay-from 原报告.json` 可在不调用模型的情况下重新评分；核心 `--resume-from 原报告.json --mode live` 只调用未通过样本。管理 runner 使用 `--resume-from 原报告.json --rerun-failed-only`。数据集哈希与模型必须相同；历史失败报告保留，不自动重试产品请求。

## 重放规则（何时重放、何时真实调用）

改动只需要在已保存的模型输出上重新验证时，用重放；重放永远不发生真实模型调用：

- **只改校验或后处理逻辑**（评分器、契约检查、语义审阅聚合、JSON 解析、生成适配器、报告后处理）：重放早前 live 报告的已保存输出，一条命令（backend 目录）：

  ```sh
  uv run python scripts/replay-evals.py ../eval-artifacts/原报告.json               # 校验/评分重放（当前解析器+评分器）
  uv run python scripts/replay-evals.py ../eval-artifacts/原报告.json --generation  # 后处理/适配器重放（保存的原始补全过当前适配器）
  uv run python scripts/replay-evals.py --latest [--generation]                    # 自动选 eval-artifacts 最新 live 报告
  ```

  重放报告 `evidence_kind` 标注零调用来源，`replay_source_hash` 绑定原报告，`model_calls_attempted` 为 0；数据集哈希不一致时 runner 拒绝重放（工具按原报告 cohort 自动加 `--include-heldout`）。

- **改了提示词（措辞/结构/版本）、模型或推理参数**：重放结果不能代表新候选，必须真实调用（`--mode live`，模型仍由 Settings 读 `.env`）。重放不能替代真实调用，也不能与真实调用的分子合并。

- 历史报告的数据集哈希与当前冻结数据集不一致时（例如核心 92 例早期批次），重放会被拒绝；这是预期保护，不要为重放而改动冻结数据集。

## 历史核心评测结果与复核

[汇总报告](verification/raw-evidence-manifest.json#raw-071)包含 64 例：创建 20/20、完善 20/20、拆分 23/24 自动检查通过；全部结构、层级和依赖校验通过。split-18 将需求关联与缺陷关联分别拆成两项，原句匹配失败仍保留，开发复核判定核心事实完整。不能宣称 64/64 自动检查或全部首次通过。

[逐例开发复核](verification/2026-10-02-core-ai-agent-review.md)记录初轮非法层级、空验收条件、反向依赖、把类别指定误当成已发生故障等问题的补测闭合，以及剩余非阻塞的业务假设、标签和呈现位置问题。汇总包含旧提示输出与新提示定向调用，每例来源可查；不等同于同一冻结提示的全量基准。64 例验收人审阅仍待签署。

## 本轮冻结评测与工程复核

固定事实标注在模型调用前确定，按主体、行为、对象和限制条件分别检查，不根据模型输出扩充词表。`assumption` 验收建议可参与已有事实覆盖，但 `question` 不作为可采纳验收条件。评分仍存在同义表达误报，报告同时保留首次检查和开发语义复核。

投影后的输出仍保留 `provenance.criteria[].fact_ids → source_facts[].quote` 引用。评分器按原子记录满足通道：`literal`（验收文本逐字命中）、`fact_ref`（被采纳验收标准通过 `fact_ids` 引用的原文命中）、`none`。引用通道仍是词汇必要条件，不等于语义蕴含；未被任何验收标准引用的 quote 不计入。原 `fact_atom_*` 与语义通过指标定义保持不变，通道结果单列（`atom_channel_counts`、`fact_ref_only_case_ids`），以便与历史报告对比。

首次冻结批次发现明确类别被忽略、未知权限扩张、循环标记被弱化等真实质量问题；保留 [首次报告](verification/raw-evidence-manifest.json#raw-079) 与 [零调用重评分](verification/raw-evidence-manifest.json#raw-078)。修订 parse.v5 / refine.v4 / decompose.v7 后重新执行固定 64 例，最终报告另存，不能用历史混合提示结果冒充本轮结果。

管理类 [当前服务重放](verification/raw-evidence-manifest.json#raw-080) 的 60 个查重/分诊原始响应全部通过，新增模型调用为 0；40 个查询旧报告未保存原始响应，明确作为继承证据，当前查询权限和执行边界另有回归，不宣称重新调用或重放。

最终 [同冻结64例报告](verification/raw-evidence-manifest.json#raw-077) 已完成：结构及创建类型/优先级/数量100%，自动全检查35/64（包含词匹配误报，不能作为语义正确率）。P50 6.984秒/P95 13.691秒。[创建逐例](verification/2026-10-02-rw03-final-create-review.md)和[完善/拆分逐例](verification/2026-10-02-rw03-final-refine-split-review.md)记录已修问题与剩余模型质量限制，不声称全部关闭。费用未知。
