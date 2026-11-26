# Go 重写交接（2026-11-16）

接手的 agent 先读本文，再读 [ADR-0016](../../adr/0016-go-backend-rewrite-before-pilot.md)、[模块清单](module-inventory.md) 和 [backend-go/README.md](../../../backend-go/README.md)。

## 1. 目标与规则

- 目标：用 Go 1:1 重写 Python 后端（`backend/app`）。Go 优先；团队试点 L01/L02 等 S1–S8、S10、S11 完成后再开始。
- 验收方式：差分验证。`bash backend/scripts/parity/run_local.sh` 起一次性 PostgreSQL，用 Alembic 建库，写固定种子数据，同时启动 Python（参照）与 Go（候选），回放 `backend/scripts/parity/corpus/*.json` 比较状态码、content-type 与 JSON。**每组语料必须 diffs: 0。**
- Go 复用 Alembic schema，不建表、不加迁移。Go 不 import、不调用 Python。
- 差异先改 Go。发现 Python 缺陷时，先记录；修复须经用户同意。到目前为止，用户每次都同意修复线上 500 和权限缺陷，并要求 Python 与 Go 同步修改。
- 权限判断一律用 `backend-go/internal/authz`。多步写入必须在同一事务里（参考 `store/workitems_write.go` 的 `transitionWorkItemTx`）。
- 停止条件：单切片超出预估 50% 时暂停并复评；同一切片的差分连续 2 周不能归零时暂停。
- 不要修改 `.env`、`deploy/`、`ai-pm-product-review.md`、`docs/manual/`。后两个是用户未提交的文件。
- 用户偏好：结果用简体中文报告，先写结论；验证强度按风险分级；每个提交只做一件事，提交信息用中文，按 `type(scope): 摘要` 格式；只在用户要求时推送。

## 2. 当前状态（master，`e27cd93`，未推送）

| 切片 | 状态 | 估计耗时 |
|---|---|---|
| S1 认证、S2 事项列表读 | 完成（早期提交） | 3、2 |
| S3 事项读写、流转、校验、标签、组件 | 完成 `18389f0`、`9639adb` | 6–6.5 |
| S4 搜索与 RQL、保存过滤器 | 完成 `7cd6eb8` | 4 |
| S5 权限矩阵（`internal/authz`） | 完成 `6e321f4` | 2.5 |
| S6 看板与事项排序 | 完成 `e418e5f` | 3 |
| S7 迭代与快照消费、`/work-items/board`、事项 `sprint` 字段 | 完成 `2964c19` | 5 |

核心切片 S1–S7 全部完成，合计约 26–27 人日，预算 28 人日。差分共 8 组语料、420 例，全部 0 差异。总预算约 66 人日，用户已接受 63 人日，多出的 3 人日尚未确认。

本轮同时完成的其他提交：ADR-0016（`684b75c`）；评测 `--trials` 与门禁改名（`f09a3b8`）；洞察页去除假数据（`ad963a5`）；评测引用通道（`c29dc16`）；移除 wiki 前端入口（`a5a7f6d`）；Python 缺陷修复，提交为 `cc4f229`、`182b2dc`、`8d3f579`、`f6358ed`、`dbd2aba`、`ebcaa7f`、`e27cd93`，内容包括设置负责人 500、跨项目迁移 500、限流 500→429、过滤器 500、naive 时间列、权限矩阵越权读取、删除带历史的看板或迭代时 500、权限页显示假矩阵。

## 3. 等用户决定的事

1. **S8 方案（阻塞 S8）**：S8 包含 Python 没有的新行为，例如候选用户分页接口、建号时不强制改密。
   - A（推荐）：Python 和 Go 都实现这些新行为，并作为 ADR-0016 的例外写进 ADR。这样差分仍能覆盖它们，前端在两种后端上都能工作。Python 侧约多 1 人日。
   - B：只在 Go 上实现，用 Go 单元测试验证；前端改动等切换到 Go 后再上线。
2. WIP 超限：目前沿用 Python 的做法，只标记 `wip_exceeded`，不拒绝移动。是否改为拒绝，用户还没回复。
3. 总预算多出的 3 人日（66 对 63）。
4. Go 端的限流还没有排进任何切片。为此差分环境给 Python 设置了 `RDTOOLS_DISABLE_RATE_LIMITING=1`。建议把限流并入 S10，或单独开一个小切片。

## 4. 下一步

1. 用户决定 S8 方案后，写 S8 任务书。范围见模块清单表二的 S8 行，对应评审稿 `ai-pm-product-review.md` 的 P0-1：
   - 自助改密页面，`MainLayout.jsx` 的“设置”死按钮；
   - 建号时可以不强制改密；
   - 候选用户接口；
   - 删除 `TeamManagement.tsx` 的 mock 和本地假成功；
   - 通知中心移出管理组，顶栏显示未读徽标；
   - runbook 增加“团队可访问部署”。
   另外一并修复：权限页在用户没有可管理的项目时一直显示“加载中…”。
2. 之后按顺序做 S9 → S10（P0-2 scheduler）→ S11（P0-3 ③④），然后可以开始试点；S12–S15 可以与试点并行。
3. S15 切换前，要处理“前端仍有入口、但不移植的模块”。名单见模块清单中的同名表，共 10 个模块，例如 ai_sdlc、automations、approvals。

## 5. 已知遗留（未修复）

- 评测：引用通道只单独记录，不计入 `semantic_*`，有 8 个样例仍判为失败；是否计入需另行决策。用户指南写“60 条样本”，实际是 64 条。
- 计划 README 中指向 `../../verification/2026-10-02-rw03-final-frozen-core.json` 的链接已失效（这个问题早已存在）。
- 后端全局搜索如果返回 `wiki_page`，命令面板会显示一条没有标签、点击无效的结果。
- Go 与 Python 的有意差异：全局搜索不返回 wiki 页面和评论；Go 没有限流；容量、AI 排期和迭代通知都还没有移植。
- 每个切片未移植的副作用（watch、通知、提及、SSE、自动化入队等），记录在 `backend-go/README.md` 的“已知差距”里，归 S9、S10 处理。
- 编号的并发唯一性由数据库约束保证；差分只覆盖顺序分配，没有测真实并发。

## 6. 工作方式（如沿用调度模式）

本轮由 Claude 负责调度和验收，实现交给 pi。pi 运行在 Herdr App 的终端里，用 `hc` 管理，不用 tmux。

- 启动：`hc run --bg --json --name rdtools-pi --cwd <repo> --outlive-parent --no-notify pi "<指向任务书的提示>"`
- 后续任务：`hc send rdtools-pi "<提示>"`
- 等待：用一个后台循环等待 `<产出目录>/pi-task-NN.DONE` 文件出现。
- 任务书结构：仓库与产出目录 → 禁改范围 → 依据 → 步骤（先写语料或失败测试，再实现）→ 验证命令 → 不超过 40 行的总结 → 最后创建 DONE 标记。pi 不提交，由验收方提交。
- 验收方每次至少重跑三项，不只看 pi 的报告：

```bash
cd backend-go && go vet ./... && go test ./...
bash backend/scripts/parity/run_local.sh            # 每组 diffs: 0
cd backend && uv run --extra dev pytest -q -p no:cacheprovider <受影响测试>
```

  如果改了 Python，再加 `uv run pyright app scripts evals` 和 `uv run ruff check app scripts evals`；PostgreSQL 回归测试需要设置 `RDTOOLS_TEST_POSTGRES_URL`。如果改了前端，再加 `npx tsc --noEmit -p . && npm run lint && npx vitest run`。

以前的任务书和总结都在 `/private/tmp/claude-501/-Users-woyin-Development-RDTools/*/scratchpad/pi-task-*.md`。这些是临时文件，可能已被清理；本文已包含继续工作所需的信息。
---

## 本轮状态补充（2026-11-17，AI 工作流五项）

本文件以上内容保持原样。本轮新增内容与最新状态入口：

- 本轮任务与状态：`docs/plans/2026-11-17-ai-workflow/HANDOFF.md`
- 逐项验收与证据：`docs/plans/2026-11-17-ai-workflow/verification.md`（**pending**：差分整轮未取得 `diffs: 0`）
- 设计与任务：`docs/plans/2026-11-17-ai-workflow/{product-design,tasks,decisions}.md`
- 端点合同：`docs/api-reference.md` 的「AI Workflow」小节
- Go 实现说明与差距：`backend-go/README.md` 的「AI 工作流五项（本轮新增）」小节

与改写直接相关的三条现状：

1. Alembic head 已从 `20261001_0035` 前移到 **`20261117_0040`**（新增两张表与 `ai_draft_adoptions.quality_feedback`，含降级预检守卫）。升级须显式指定隔离库并设置 `RDTOOLS_DOTENV_DISABLED=1`，不要裸跑 `alembic upgrade head`。
2. Go 侧新增 AI 路由；因 Go 1.22 ServeMux 冲突，排期读取路由改为子树分发，`internal/api/server_routes_test.go` 提供整机注册护栏。
3. 本轮全部改动**未提交、未推送**（21 个已跟踪文件为 M、58 项未跟踪）。

### 本轮实际使用的验收命令（替换下文 `uv run` 写法）

- Python：`cd backend && .venv/bin/python -m pytest <路径> -q -p no:cacheprovider`（`uv` 在 `~/.local/bin/uv`，不在默认 PATH；需要时先 `export PATH="$HOME/.local/bin:$PATH"`）
- Go：`cd backend-go && go build ./... && go vet ./... && go test ./... -count=1`（PG 用例需 `RDTOOLS_TEST_DATABASE_URL`）
- 前端：`cd frontend && npm run typecheck && npm run lint && npx vitest run`
- 差分：`bash backend/scripts/parity/run_local.sh`（14 组每组 `diffs: 0`；**本轮尚未取得**）
