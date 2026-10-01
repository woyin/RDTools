# 验证记录与实施门禁

> 归档于 2026-09-30：保留原始设计和历史证据，不作为当前实施指令或功能现状。当前范围与任务见[有效计划](../../../plans/2026-09-28-jira-replacement/README.md)。

日期：2026-09-26，代码基线 `672c3298acea06fe694f9639e7b280101ac3f717`。
本文件保留分析阶段证据与实施门禁；实施后的命令、结果和限制见 [实施记录](execution-log.md)。下方“本轮”均指原分析阶段，不能替代当前实现验证。

## 1. 本轮已经运行

- 初始 `git status --short` 为空；本轮产物仅在 `docs/plans/2026-09-26-ai-native-gap-closure/` 和 `docs/research/`。
- 对关键入口、定义和调用方进行源码检索，结论与范围见 [分析](00-gap-analysis.md)。
- 分析文档第 6 节所列 12 个测试文件：**65 passed in 3.10s**。没有外部模型或数据库调用。
- 两个内存 SQLite 行为探针复现：领取 session 关闭后租约回滚；改变断言 payload 不清除 passed。
- 计划校验覆盖：56 个任务 ID 唯一、直接依赖存在、无自依赖/环、全部 gap 有任务、每项有范围/验收/验证/回退/提交、Markdown 与 JSON 内容一致、本地链接及锚点存在。

这些测试通过只证明其覆盖的组件行为；两个探针揭示的缺口仍然存在。本轮未实施修复。

## 2. 两个探针的复现方法

在 backend 执行下面的 Python。它只创建内存测试数据库；`create_all` 在这里仅用于一次性测试，不是生产迁移方案。预期输出为当前缺陷的观测结果，修复后应改变。

```bash
uv run --frozen python - <<'PY'
import asyncio
import json
import uuid

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.core.database import Base
import app.models
from app.models.user import User
from app.models.project import Project
from app.models.work_item import WorkItem
from app.models.execution_job import ExecutionJob
from app.execution.jobs import claim_due_job
from app.work_items.specs import (
    ExecutableSpecCreate, replace_specs_for_work_item, verify_spec,
)

async def main():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            user = User(username='gap-probe', email='gap-probe@example.test')
            db.add(user)
            await db.flush()
            project = Project(name='Gap probe', key='GAPPROBE', owner_id=user.id)
            db.add(project)
            await db.flush()
            item = WorkItem(project_id=project.id, reporter_id=user.id, title='Probe')
            job = ExecutionJob(project_id=project.id, action='agent_run', payload={})
            db.add_all([item, job])
            await db.commit()
            item_id, job_id = item.id, job.id
        async with sessions() as db:
            job = await claim_due_job(db, worker_id='probe')
            print(json.dumps({'before_close': job.status,
                              'has_token': job.lease_token is not None,
                              'attempts': job.attempt_count}))
            # Mirrors current worker's exit after claim without commit.
        async with sessions() as db:
            job = await db.get(ExecutionJob, job_id)
            print(json.dumps({'after_close': job.status,
                              'has_token': job.lease_token is not None,
                              'attempts': job.attempt_count}))
            common = dict(rule_id=uuid.uuid4(), then_clause='status is expected',
                          assertion_type='api_contract')
            rules = await replace_specs_for_work_item(db, item_id, [
                ExecutableSpecCreate(**common, assertion_payload={'expected': 200})
            ])
            await verify_spec(db, rules[0].id, passed=True)
            changed = await replace_specs_for_work_item(db, item_id, [
                ExecutableSpecCreate(**common, assertion_payload={'expected': 500})
            ])
            print(json.dumps({'payload': changed[0].assertion_payload,
                              'status': changed[0].status,
                              'has_verification_time': changed[0].last_verified_at is not None}))
    finally:
        await engine.dispose()

asyncio.run(main())
PY
```

当前观测：`leased/true/1 → pending/false/0`；`expected=500, status=passed, has_verification_time=true`。
修复验收必须通过 worker 的真实 session/进程路径，以及规约受管写入入口；不能只修改探针让输出符合预期。

## 3. 任务卡验证标记

| 标记 | 要证明的内容 | 执行位置/命令 |
|---|---|---|
| DOC | 链接、ID、状态与证据准确，任务图无环 | 解析本目录 Markdown/JSON；`git diff --check`；纯文档不要求业务全量测试 |
| BE | 当前任务的真实用例行为、错误/事务边界 | backend：`uv run --frozen --extra dev python -m pytest -q tests/<目标>`，以及下列静态检查 |
| API | HTTP schema、生成类型及 MCP 工具契约相符 | frontend：`npm run generate:api-types`；生成文件随行为同提交；MCP 注册/策略测试 |
| M | 模型与迁移一致，存量数据可升级 | 临时空库 upgrade/check、唯一 head；临时旧 schema 副本升级；见下文 |
| PG | 独立连接下的 CAS/租约/预算/唯一键语义 | backend：显式一次性 `RDTOOLS_TEST_POSTGRES_URL`，`uv run --frozen --extra dev python -m pytest -q tests/postgres` |
| FE | 页面请求失败、并发请求与成功回执行为 | frontend：目标 Vitest、lint/typecheck/build |
| EXEC | 进程、容器、文件/网络/资源和回收的真实行为 | 一次性测试仓库与容器；哨兵读取、直连探针、超时/取消；不以 CLI 参数断言替代 |
| OPS | 默认部署、持久卷、健康和停启路径可用 | 独立非秘密配置启动栈，重启/恢复演练，不读取或输出业务 `.env` |
| E2E | 人实际使用的前后端路径贯通 | frontend：`npm run test:e2e -- e2e/<目标>.spec.ts`；固定模型只证明产品流程 |
| EVAL | 模型/提示词/检索/工具配置的实际质量 | AN-V04 新 runner，记录版本、全部 trials、expected/forbidden、费用；完成后再记录具体可执行命令 |
| FULL | 当前仓库全部 CI 门禁 | README 与 `.github/workflows/ci.yml` 的测试、编译、类型、lint、迁移、生成类型、前端与 PG/E2E，再加本轮新门禁 |
| LIVE | 真实用户/模型/工具/托管环境的结果 | AN-L01/L02；记录标识、时间、费用和限制，外部缺口保持 waiting_external |

卡片中的新测试文件由对应提交新增；目录描述不是可原样运行的命令。每项先运行相关检查，再通过所有现有 CI。阶段候选交付执行 FULL，只有环境或代码仍适用的结果才可复用。

## 4. 通用实施命令

后端（任务测试文件需替换为实际路径）：

```bash
cd backend
uv run --frozen --extra dev python -m pytest -q tests/<目标测试文件>.py
uv run --frozen python -m compileall -q app
uv run --frozen python -m pyright app scripts
uv run --frozen python -m ruff check app scripts
```

前端：

```bash
cd frontend
npm test -- src/<目标测试文件>
npm run lint
npm run typecheck
npm run build
```

临时数据库迁移，不对当前业务库执行试验性操作：

```bash
cd backend
migration_probe_dir="$(mktemp -d)"
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$migration_probe_dir/rdtools.db" uv run --frozen python -m alembic upgrade head
RDTOOLS_DATABASE__URL="sqlite+aiosqlite:///$migration_probe_dir/rdtools.db" uv run --frozen python -m alembic check
uv run --frozen python -m alembic heads
```

PostgreSQL 测试复用 [README 的一次性数据库步骤](../../../../README.md)。未设置 URL 而 skip 的测试不算 PG 通过；事务/并发改动不能只用 SQLite 作验收。
涉及事项状态查询/批量流转性能时，追加 README 既有性能基准，保留 p95/SQL 数门槛；本轮不降低现有要求。

## 5. 新验收门槛的性质

- 不重复副作用、不能越权、不能把陈旧证据视为通过、关键页面不能伪成功：是本计划的正确性不变量，必须全部满足。
- 长任务跨至少两个租约周期、多 worker 竞争、容器绕代理探针：是验证执行路径的必要场景，不是对线上吞吐的承诺。
- 评测初始每任务至少 3 次 trial、一个基线迭代加两个试点迭代：是建议的起始观察设计，不构成统计显著性或行业标准。
- 模型成功率、人工分钟数、费用和延迟阈值：在实际任务基线后、试点前登记，禁止观测后为成功改阈值。无足够样本就报告样本量与限制。
- 首个受控 PR 证明外部交付接通；扩大自动范围必须同时满足质量、成本与异常处理门槛，不把 PR 数量当最终价值。
