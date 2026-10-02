# 最终候选工程验证（2026-10-02）

验证时候选未提交，基线 af5e4d9；用户后续授权提交的实际SHA见 [提交清单](2026-10-02-development-commits.json)，源内容相同，验证证据复用。[候选清单](2026-10-02-development-candidate.json)及[逐文件哈希](2026-10-02-rw04-source-manifest.json)是追溯依据。受控文件核对一致。

完整命令 `bash docs/plans/2026-09-28-jira-replacement/verify-all.sh`（日志 `/tmp/rdtools-rw04-corrected-final-gates.log`）执行644秒：13项PASS，FE-TEST失败，LIVE默认opt-in跳过。BE3250 passed/112既有skipped；覆盖率98 passed；真实PG105 passed；E2E34 passed。失败为既有SprintReports单测在报表effect执行前断言请求发生，不是产品请求错误。

只修改 `frontend/src/__tests__/pages/SprintReports.test.tsx`：等待实际报表数据出现，再保持原s2请求/项目断言。旧单文件3passed不能否定全量实际竞态；修复后全FE41文件/237测试通过。补跑 `bash docs/plans/2026-09-28-jira-replacement/verify-all.sh --gates FE-LINT,FE-TEST,FE-TYPE` 退出0，三项PASS；日志 `/tmp/rdtools-rw04-frontend-corrective-gates.log`。完整运行后的唯一源码差异由manifest.changed_since_full_run记录，后端、生产前端、E2E、迁移、数据集与验证脚本完全一致，因此其他门禁沿用这次完整运行的有效通过证据。

结论：14项必需门禁各有当前适用的通过证据，组合为完整运行和相关补跑；**不是一次完整脚本全绿**。未为单测时序修改重复后端、PG或E2E。真实模型评测另有冻结64例，不能将LIVE跳过或stub64/64解释为模型语义全部通过。

首次697秒运行的Redis会话竞态与配置加载覆盖输入失败另存[首次记录](2026-10-02-rw04-first-run.md)。Redis以事件握手修复；配置以加载/刷新/配置失败期间禁止编辑和保存修复，日期查询仍可用；先红后绿及29事件测试/5配置单测/隔离依赖E2E都有日志。失败与源快照保留，不覆写历史。
