# S8 验证记录

方案 A：用户批准 Python 与 Go 同步提供 S8 行为。调查发现 Python 已有候选用户分页、可选强制改密及对应权限，因此复用生产实现，只补 Python 回归测试。Go 与前端新增代码尚未提交或推送。

## 已验证范围

账号创建、管理员列表与账户操作、自助改密及旧令牌失效、候选用户分页搜索及项目权限、项目成员管理、站内通知列表与未读和已读操作。前端包含管理员建号入口、无项目时的权限页空态、通知已读后的徽标刷新。

## 独立验证

- `cd backend-go && go vet ./... && go test ./...`：通过。
- `bash backend/scripts/parity/run_local.sh`：九组分别为 15、77、38、78、36、56、43、77、87 例，合计 507 例，每组 `diffs: 0`。脚本中的 PostgreSQL store 回归通过。
- Python 受影响测试：`test_admin_users_api.py`、`test_admin_users_extra.py`、`test_teams_permissions.py`、`test_teams_extra.py`、`test_notifications_extra.py`、`test_auth_flows.py`、`test_s8_optional_password_change.py`：85 passed。该证据之后 Python 源码与测试未变。
- `git diff --check`：通过。

本次会话独立验证日志保存在 `/private/tmp/rdtools-s8/accept-final-go.log`、`accept-final-parity.log`、`accept-pytest.log`。临时路径不作为长期归档保证。

## 复用实现者验证

已读取本次实现者日志：`uv run pyright app scripts evals` 为 0 errors；`uv run ruff check app scripts evals` 通过；前端 TypeScript 检查、lint 通过（1 条既有 hook warning），Vitest 为 52 文件、298 例通过。上述验证后相关源文件未变。

## 验收边界

上述范围的自动化检查通过，不等于部署、团队试点或所有输入的完整等效验收。

- 邮箱校验覆盖主路径与明确的非法输入；引号本地部分、display-name 形式仍未完整对齐 EmailStr，不能宣称全部邮箱输入 1:1。
- Webhook/Slack 出站投递尚未移植；Go 对这些渠道返回 501。试点范围为站内通知，此状态不代表批准长期保留差异。
- 受管 Agent 账号、团队级 CRUD、email-status、通知偏好不在本次已验证范围；通知偏好归 S9。
- 广播通知可出现在列表，但不计入个人未读数且不能由 read-all 标记。Go 沿用 Python 行为，未擅自修复参照。
- Python 对数据库中非法 role 值的用户列表响应可能返回 500。已记录，未修改 Python 生产实现。
- 未验证真实并发、浏览器端到端操作、团队可访问部署及备份恢复演练。runbook 是操作说明，不是部署完成证据。

本次不改变预算、WIP 策略、后续限流排期或试点门槛。
