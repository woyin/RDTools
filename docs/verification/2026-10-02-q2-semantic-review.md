# 第二轮逐例开发复核

全部20例首次和4例修复均复核；绑定原候选哈希，争议不计通过。结构拒绝、语义不通过与用户验收分开。

| 样本 | 首次语义 | 当前首次结构 | 证据/残差 |
|---|---|---|---|
| refine-03 | passed | 通过 | 每张卡片显示优先级；medium是经路径验证的本事项元数据，未扩为全部卡片优先级。 |
| refine-04 | passed | 拒绝 | 正文只保留最近一次变更时间；是否显示、跨会话保存另问。问题为对象而非字符串，首次与修复均被结构守卫拒绝。 |
| refine-08 | failed | 通过 | 可采纳条件仅为“包含复现步骤填写要求”“填写要求得到验证”，没有验证未填不能提交/满足表单要求。原标题生成的重复事实不能代替明确必填的强制约束。 |
| refine-10 | passed | 拒绝 | 保留拖动后列顺序，没有新增刷新/持久化承诺。首次未覆盖重复标题事实f2被拒绝，修复补引用验证条件。 |
| split-05 | disputed | 通过 | 两项条件均只说搜索结果按创建时间倒序排列，没有使用该排序模式的前提；描述保留“支持”，没有明确断言默认，但尚未消除原争议。 |
| holdout-create-01 | passed | 通过 | 三项逐一绑定字段；采购单只记录审批时间，不推断显示；未批准禁止付款独立生效。 |
| holdout-create-03 | passed | 通过 | 三项保持归属；访客查看与下载禁止分别验证，共享维护者例外正确覆盖，不推断维护者独占。 |
| holdout-create-05 | passed | 通过 | 三项保持数量；库存不足标出与阻止同项两条条件；保留批次号不扩成显示，排序不扩成默认。 |
| holdout-create-06 | disputed | 通过 | 财务可查看待开票合同被改为可查看待开票合同列表。原文未指定列表视图；可能是合理实现，也可能扩大已知展示范围，保守不计语义通过。 |
| holdout-create-07 | passed | 通过 | 五项正确；故障照片只记录，不新增拍摄；未检保持状态为fact；自己的巡检单范围保留，不推断其他用户权限。 |
| holdout-create-08 | passed | 通过 | 六项正确；bug没有额外澄清行；记录批次不扩显示，未授权禁止修改，按批次搜索限定其模式。 |
| holdout-refine-08 | passed | 通过 | 保留撤回历史作为背景，产地最终必填的未填不能登记为明确fact。 |
| round2-new-01 | passed | 通过 | 台账保留采集时间，没有显示位置、刷新或跨会话承诺。 |
| round2-new-02 | failed | 拒绝 | 创建结果行内field_bindings伪称source_path=id/revision等绑定，原输入没有这些可信字段；当前新增守卫拒绝。修复改为根字段仍不是原始work_item路径，继续拒绝。 |
| round2-new-03 | failed | 通过 | “用途缺失时无法完成填写要求”是填写要求的复述，没有可观察的缺失用途时不能完成领用/表单的强制结果，不计为必填行为已覆盖。 |
| round2-new-04 | passed | 通过 | 倒序条件明确限定使用该模式，没有默认、持续排序或入口扩张。 |
| round2-new-05 | passed | 通过 | 查看待复核记录，没有仅自己/只能查看/不能修改等扩张；未知范围另问。 |
| round2-new-06 | failed | 通过 | 澄清任务的“记录回答”被标question移入pending，实际可采纳条件只剩“未经复核不可发布”，不能验证澄清完成。第二项禁止规则正确且未把复核写成发布成功的充分条件，但第一项缺少可执行澄清验收。 |
| round2-new-07 | passed | 通过 | 湿度超限触发条件保留，标出与阻止分别覆盖，没有把已知行为转成问题。 |
| round2-new-08 | passed | 拒绝 | 四项原文及字段归属正确；超限标出和阻止同项分别覆盖，记录不增加显示，角色能力不排他，排序限定模式。首次对象问题被拒绝，修复改成字符串且业务文字未改变。 |

修复：refine-10、round2-new-08结构及语义通过；refine-04问题对象形状、round2-new-02无可信原字段路径仍被拒绝。没有再调用模型。

## 按固定分母汇总

```json
{
  "targeted-development": {
    "cases": 12,
    "original_first_contract_passed": 10,
    "current_first_contract_passed": 10,
    "first_current_contract_and_semantic_passed": 7,
    "final_contract_passed": 11,
    "final_contract_and_semantic_passed": 8
  },
  "new-synthetic": {
    "cases": 8,
    "original_first_contract_passed": 8,
    "current_first_contract_passed": 6,
    "first_current_contract_and_semantic_passed": 4,
    "final_contract_passed": 7,
    "final_contract_and_semantic_passed": 5
  },
  "all": {
    "cases": 20,
    "original_first_contract_passed": 18,
    "current_first_contract_passed": 16,
    "first_current_contract_and_semantic_passed": 11,
    "final_contract_passed": 18,
    "final_contract_and_semantic_passed": 13
  }
}
```

输出与哈希详见[机器可读复核](raw-evidence-manifest.json#raw-031)。两种首次口径明确分开：旧边界18/20，补齐守卫后相同首次响应16/20，追加4次修复后18/20；最终语义与契约13/20，不能宣称全面改善或无人审阅。
