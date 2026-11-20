# 并发证据报告（acceptance evidence 的锁与 CAS）

- 日期：2026-11-17
- 结论：**两条真实双连接证据均通过**（Python 3 例、Go 1 例），均使用独立隔离 PostgreSQL，容器用后删除。
- 记录 owner：本轮收尾执行会话（原指派给 `rd-evidence-backend`，其未落盘，由收尾执行者按 Main 指示代跑代写；该 actor 不再需要此文件）。

## 1. 环境

| 项 | 值 |
|---|---|
| 镜像 | `postgres:17-alpine` |
| 容器 | `rdtools-conc-pg`（Python 用）/ `rdtools-full-pg`（Go 全量用），均已 `docker rm -f` |
| 端口 | 55437（Python 测试库 `rdtools_ai_conc_test`）/ 55438（Go 全量库 `rdtools_ai_full`） |
| 迁移 | `RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_DATABASE__URL=… alembic upgrade head` → `exit=0`（head `20261117_0040`） |
| 默认 `.env` | 未触碰 |

## 2. Python 侧（真实双连接）

命令与结果：

```bash
cd backend && RDTOOLS_TEST_POSTGRES_URL='postgresql+asyncpg://rdtools:<临时口令>@127.0.0.1:55437/rdtools_ai_conc_test' \
  .venv/bin/python -m pytest tests/postgres/test_acceptance_evidence_pg.py -q -p no:cacheprovider
# exit=0 → 3 passed in 7.51s（日志 /tmp/conc-py.log）
```

用例与断言点：

| 用例 | 断言 | 结果 |
|---|---|---|
| `test_cas_waits_for_the_lock_and_rejects_the_stale_revision` | 连接 A 持 `SELECT … FOR UPDATE` 并把 revision 1→2；连接 B 同时保存 expected_revision=1。B 必须阻塞（0.2s 后仍未完成），A 提交后 B 得到 409「事项已更新，请刷新后确认当前版本」，且证据表 0 行 | PASS |
| `test_concurrent_duplicate_saves_keep_one_row` | 两个连接同时提交同一载荷：返回同一 id，一次 `created=True` 一次 `False`，表内仅 1 行，无唯一冲突逃逸 | PASS |
| `test_same_content_in_a_newer_revision_is_a_new_row` | r2 保存成功；revision 升至 r3 后同内容再次提交 → 新行，`work_item_revision` 依次为 [2, 3] | PASS |

覆盖的缺陷：读快照后比对（无锁）会被并发 bump 穿透；指纹不含 revision 时 r2 会被 r1 旧行拦截。

## 3. Go 侧（真实双连接）

```bash
cd backend-go && RDTOOLS_TEST_DATABASE_URL='postgresql://rdtools:<临时口令>@127.0.0.1:55437/rdtools_ai_conc' \
  go test ./internal/api -run TestAcceptanceEvidencePostgresConcurrency -count=1 -v
# exit=0 → --- PASS: TestAcceptanceEvidencePostgresConcurrency (0.33s)（日志 /tmp/conc-go.log）
```

同一用例覆盖三点：（1）持锁事务提交后保存返回 stale、revision=2、证据 0 行；（2）两 goroutine 同载荷 → 同 id、一次 created 一次 replay、单行；（3）r2 与 r3 同内容 → 新行且第二行 `work_item_revision=3`。

## 4. 复跑方式

1. 起容器：`docker run -d --name <name> -e POSTGRES_DB=<db_test> -e POSTGRES_USER=rdtools -e POSTGRES_PASSWORD=<临时口令> -p <port>:5432 postgres:17-alpine`（库名必须含 `test` 才通过 conftest 守卫）。
2. 迁移：`RDTOOLS_DOTENV_DISABLED=1 RDTOOLS_DATABASE__URL=… alembic upgrade head`（变量名必须是 `RDTOOLS_DATABASE__URL`，写成 `DATABASE_URL` 会静默回落 SQLite）。
3. 跑上面两条命令。
4. 用完 `docker rm -f <name>`。

## 5. 未覆盖

- 未用真实厂商模型 API 验证（并发证据与 provider 无关）。
- 未做跨进程（两个独立 Go 进程）竞争；Go 侧为同进程两条连接。