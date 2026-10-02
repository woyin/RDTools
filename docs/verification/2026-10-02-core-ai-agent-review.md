# 2026-10-02 核心 AI 逐例开发复核

开发 Agent 依据合成输入与保存输出审阅；不是验收人签署，也不是团队试运行。用户授权合成样本和指定模型 z.ai/glm-5.3-flash。费用未知。

最终证据为 64 个样本的混合提示版本与显式来源，非同一冻结提示的首次全通过。创建 20/20、完善 20/20、拆分 23/24 自动检查通过；split-18 的原句匹配失败保留，开发复核判定两条子项合计保留完整事实。全部结构和层级/依赖检查通过；安全拒绝不是普通拆分数量失败。初轮失败与后续重试报告均保留。

模型建议仍有非阻塞的业务假设（邮件位置、导出角色范围、非工作日口径、撤销状态）和标签清理点；开发复核不会替用户采纳。所有建议需现有草稿确认流程，验收人应核对事实标记与细节，不得将自动评分视为完整信息忠实度。

| 样本 | 开发复核 | 证据来源 |
|---|---|---|
| create-01 | 核心事实保留；历史输出将类型/优先级加入 labels，属于非阻塞清理点，最新提示已禁止自动补标签。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-02 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-03 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-04 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-05 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-06 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-07 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-08 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-09 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-10 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-11 | 历史输出擅自限定邮件正文位置，最新 parse 提示将未知位置列为问题；应由验收人确认具体位置。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-12 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-13 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-14 | 初轮把指定 bug 推断为已发生越权，首次修复又偏离业务目标；最终单例恢复业务标题与禁止关闭条件，故障现象列为问题。 | 2026-10-02-intake-semantic-closure.json |
| create-15 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-16 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-17 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-18 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-19 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| create-20 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-01 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | 2026-10-02-requirement-semantic-canary.json |
| refine-02 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-03 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-04 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-05 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-06 | 撤销后的具体状态及已提交边界均标为 assumption，采纳前需确认，不能当作事实。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-07 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | 2026-10-02-requirement-features-glm-closed.json |
| refine-08 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | 2026-10-02-requirement-features-glm-closed.json |
| refine-09 | 非负责人导出禁止属于假设，问题列表有明确澄清；不作为确认的权限规则。 | 2026-10-02-requirement-features-glm-closed.json |
| refine-10 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-11 | 最新定向调用不再把邮件正文位置标为事实；位置列为问题。 | 2026-10-02-final-semantic-closure.json |
| refine-12 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-13 | 非工作日排除和行列呈现均为 assumption，需确认业务口径。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-14 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-15 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-16 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-17 | 最新定向调用将展示方式列为 assumption，保留实际修改人核心行为；历史保留方式列为问题。 | 2026-10-02-final-semantic-closure.json |
| refine-18 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| refine-19 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | 2026-10-02-requirement-features-glm-closed.json |
| refine-20 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-01 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-02 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-03 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-04 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-05 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-06 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-07 | 初轮实现反向依赖验证；最新定向结果为验证依赖实现，无环。 | 2026-10-02-requirement-semantic-canary.json |
| split-08 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-09 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-10 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-11 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-12 | 初轮 epic 下混入 subtask；补测为 story/task，均直接挂到父 epic。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-13 | 初轮 epic 下混入 subtask；补测为 story/task。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-14 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-15 | 最新定向调用删除泛化验收句；保留标出循环与阻止保存事实，验证依赖实现。验收人可继续细化标出方式的观察步骤。 | 2026-10-02-final-semantic-closure.json |
| split-16 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-17 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-18 | 自动原句匹配失败；需求关联和缺陷关联分别落入两条子项，合起来完整保留原意，属于评分误报。 | 2026-10-02-requirement-features-glm-closed.json |
| split-19 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-20 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-21 | 补测先澄清导出范围，再实现，非空验收条件，故事点未知为 null。 | 2026-10-02-requirement-features-glm-closed.json |
| split-22 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-23 | 核心输入事实保留；未知细节按问题/假设审阅，未发现新的严重编造或非法层级。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |
| split-24 | subtask 无法继续拆分，空 items 和冲突问题构成安全拒绝，未修改父类型。 | ../docs/verification/2026-10-02-requirement-features-glm-reviewed.json |

## 故障闭合与工程边界

512 输出预算引发空响应、完整 JSON 围栏无法解析、无效查重返回空结果的问题已有针对性测试。SDK 只对结构化服务发送 JSON 与 GLM low 预算选项，普通聊天不变。完整门禁与最终提示定向回归分开记录，最新提示仍需验收人审阅；不是性能或团队采纳承诺。

原始报告：[首轮](2026-10-02-requirement-features-glm-final.json)、[第一次补测](2026-10-02-requirement-features-glm-reviewed.json)、[第二次补测](2026-10-02-requirement-features-glm-closed.json)、[汇总重评分](2026-10-02-requirement-features-glm-regraded.json)。汇总未新增调用，每例来源和 prior_attempts 可查。
