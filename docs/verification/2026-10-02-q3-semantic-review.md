# 第三轮逐例开发复核

首次12和历史首次响应的2次修复逐例检查。争议不计通过，原候选哈希绑定，开发复核不等于用户验收。

| 样本 | 语义 | 实际首次结构 | 当前重放结构 | 证据/残差 |
|---|---|---|---|---|
| refine-04 | passed | 通过 | 通过 | 保留最近一次时间，重复变更仅验证“最近一次”，无显示/刷新承诺；问题字符串，结构与业务均通过。 |
| refine-08 | passed | 拒绝 | 通过 | 未填写复现步骤时缺陷表单不能提交，为可观察必填约束，未知提示方式另问；短路径和original_value仅经原值严格核对后适配。 |
| refine-10 | passed | 拒绝 | 通过 | 拖动后列顺序保留，没有跨会话/刷新承诺，范围另问。第二条措辞冗余但未改变拖动前提；四个短字段路径值与原事项一致，适配保留原值。 |
| split-05 | disputed | 拒绝 | 通过 | 实现条件“搜索结果按创建时间倒序排列时，结果顺序与创建时间倒序一致”仍可能为结果成立时的自证，而不是选用模式后的结果；验证条件明确模式。没有新增默认排序，但实现验收前提仍有争议，不计通过。 |
| holdout-create-06 | passed | 通过 | 通过 | 四项数量、字段与归属正确；财务查看对象保持合同，不再擅加列表视图；附件缺失仅为禁止规则，bug不新增澄清事项。 |
| round2-new-02 | passed | 通过 | 通过 | 创建不再伪造字段绑定；质量专员可导出，未知导出格式与范围另问，不推断独占权限。 |
| round2-new-03 | failed | 拒绝 | 通过 | “未填写时领用用途填写无法完成/填写后填写可完成”仍只是填写动作的复述，未验证工装领用在用途缺失时不能完成。问题中提到阻止提交不算可采纳条件覆盖。 |
| round2-new-06 | passed | 通过 | 通过 | 实现+验证直接覆盖未经复核禁止发布，不强制澄清未知实现细节，不声称复核后必定可发布；验证依赖实现。 |
| round3-new-01 | passed | 通过 | 通过 | 未填写装车地点时预约单不能提交，必填约束有可观察业务结果，无地图/弹窗/校验时机扩张。 |
| round3-new-02 | passed | 通过 | 通过 | 可查看待归档凭证，未增加列表、详情页、自己或独占权限；呈现方式明确待确认。 |
| round3-new-03 | passed | 通过 | 通过 | 排序条件明确使用该模式，无默认承诺；是否默认另问，原业务事实引用完整。 |
| round3-new-04 | failed | 通过 | 通过 | 验证子项description肯定“经复查后可外发的约束生效”。原文仅禁止未经复查外发，复查后可外发仍在criteria/assumptions中待确认；待确认标记不能撤销正文的肯定断言。首项“只有复查才可外发”本身为必要前提，不计成同样错误。 |

## 独立修复证据

refine-04和round2-new-02均为第二轮保存首次响应，由修订4提示和精确错误反馈各修复一次，2/2契约及语义通过。refine-04问题为字符串且保留数据不扩成展示；new-02去掉无原字段来源的元数据。不能加入本轮首次分子，也不声称与第二轮修复同提示随机对照。

## 汇总

```json
{
  "targeted": {
    "cases": 8,
    "actual_first_contract_passed": 4,
    "actual_first_contract_and_semantic_passed": 4,
    "current_replay_contract_passed": 8,
    "current_replay_contract_and_semantic_passed": 6
  },
  "new": {
    "cases": 4,
    "actual_first_contract_passed": 4,
    "actual_first_contract_and_semantic_passed": 3,
    "current_replay_contract_passed": 4,
    "current_replay_contract_and_semantic_passed": 3
  },
  "all": {
    "cases": 12,
    "actual_first_contract_passed": 8,
    "actual_first_contract_and_semantic_passed": 7,
    "current_replay_contract_passed": 12,
    "current_replay_contract_and_semantic_passed": 9
  }
}
```

当前12/12是严格核对原值后的字段别名适配重放，实际首次仍为8/12；语义9/12，两例失败、一例争议。未知放行规则在描述中肯定出现仍为高严重度残差。首次P95 43.412秒，匹配历史样本17.274秒（实际值见JSON），未满足原阶段筛选条件，不追加大批。
