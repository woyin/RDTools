# Go 历史迁移工具

87 个历史 revision 和新增 Go 修订 `20261120_0041` 均已实现，共 88 个。当前 head 为 `20261120_0041`。新增修订允许无项目执行任务；有 NULL 项目任务时拒绝降级，不清除业务数据来绕过护栏。

Go CLI 提供 `up/down/status`。运行时只使用内嵌逐版本 SQL、父图、Go 数据转换和 PostgreSQL；不读取或执行 Python。一次性开发期 DDL 导出脚本已移除。没有使用当前 schema 快照替代历史链。

## 使用

在 `backend-go` 中运行，schema 必须已存在：

```sh
DATABASE_URL='postgres://...' go run ./cmd/migrate status --schema target_schema
DATABASE_URL='postgres://...' go run ./cmd/migrate up --schema target_schema --target head
DATABASE_URL='postgres://...' go run ./cmd/migrate down --schema target_schema --target 20261001_0035
```

`up` 默认 head，`down` 必须明确指定目标（可用 base）。`status` 输出 Alembic heads 和全部实现 ID。未知 revision、非法 frontier、缺失实现都会明确报错。`TestCoverage` 检查实现数 88、空库完整计划 88 步、未实现清单为空。

父图保留历史分支。独立升级一条分支不会移除兄弟分支；`alembic_version` 支持多个 head，合并版本执行实际 DDL 后保存正确 frontier。

所有迁移调用使用数据库内统一 session advisory lock。该锁只约束使用同一锁的迁移工具；运行期间应停止其他 Alembic 或手工迁移。每个 revision 的 DDL、检查、回填和 frontier 更新同属一个事务；多步路径逐步提交，不是整条路径原子提交。

## 数据语义与硬限制

- 需求合并保留状态/类型映射、描述附加、已关联事项的空字段填充、父链向 epic 祖先重挂、related link、历史 ID 映射和消费者引用回填。删 requirements 前检查每行映射覆盖；不足则整步拒绝。
- issue 合并保留历史 key alias、标签、需求/事项关联、release/sprint/test case 关联、AI 分诊评论、编号和 rank。删 issues 前检查覆盖，并迁移 source_key、建立唯一约束。唯一约束失败会回滚新列和数据。
- sprint 孤立行转成 work item，保留文本、积分、负责人和时间；按原规则清理重复/冲突 membership。降级回填独立字段，保留升级创建的 work item。
- RQL 转换保留旧 conditions。可转换条件按原规则组合；不支持的条件写迁移报告，全部无法转换时 rql 保持 NULL。它不会把无法表达的条件伪装为已转换。项目 UUID 解析、引用引号、排序与嵌套值使用对应的历史转换逻辑。
- event sequence 按 project、created_at、id 回填，兼容列已存在的情况。workflow 为每个既有项目建立七个系统状态。
- 甘特映射保留同项目既有关联、旧 ID、日期/进度修正说明、有效人类成员判断、alias 冲突避让及编号计数。只有同项目、finish_to_start、零 lag 且无环的依赖可投影为 blocks；其他依赖保留兼容记录及说明。已有任何 task/dependency mapping 时拒绝降级该版本。
- 原有 lineage、operation/effect receipt、workspace、spec receipt、AI decision receipt、system job、未知 usage 等数据拒降检查继续保留。
- 0040 降级先锁三张相关表，再检查 schedule receipt、acceptance evidence、非 SQL NULL quality_feedback，全部通过后才执行 DDL。JSON null 也是非 SQL NULL 数据。
- **完整历史支持不代表有数据时无损可逆。** 原历史 0015/0017 的降级仅重建空 requirements/issues，不能恢复原行；0014 降级保留已创建事项但移除映射/需求字段，0016 降级删除其 issue 转换事项及相关附属记录，0010 降级折叠新类型，0013 降级保留默认看板，0028 降级恢复整数列。这些原有语义未改成伪恢复。历史数据违反旧约束时，降级可因约束失败并整步回滚。
- 数据量和旧数据组合未做穷举或性能验收。应用继续写入期间的全历史升级不属于已验证部署方式；advisory lock 不阻止业务写入。

## 明确记录的历史缺陷修正

1. baseline 降级先删引用 test_cases 的 issues，避免原删除顺序违反外键（此前已交付）。
2. `20260713_0017` 降级使用 `DROP INDEX IF EXISTS`，安全处理升级时因缺表/列而跳过的索引。本轮在真实初始链和稀疏 schema 上验证了修复；不再保留此前记录的已知降级 bug。
3. 需求/issue/sprint/Gantt 新建 work item 时显式写入 `clarification_questions=[]`。该列此前已去掉 server default；原迁移遗漏值会导致有数据升级失败。
4. `20260928_0015` 降级恢复 requirements.work_item_id 外键时保留 `fk_requirements_work_item_id` 名称。原恢复脚本没有指定名字，导致更早的 0002 无法按名删除外键。本轮空库全链往返已验证。

## 验证证据

本轮在已有 55439 隔离 PostgreSQL 容器运行。连接凭据未输出；所有测试自行创建唯一 schema，固定 search_path，结束时只删除对应测试 schema。不重置数据库，不写 public 或业务 schema。

新增和受影响的 8 项 PostgreSQL gates 全部 PASS：

| 测试 | 实际验证 |
| --- | --- |
| TestPostgresEmptyHead | 空 schema→head→20260729_0020→head→base→head，head 为 20261117_0040 |
| TestPostgresHistoricalDataToHead | 带需求、issue、sprint、filter、event、Gantt 旧数据连续升级到 head；覆盖不足拒删；Gantt 拒降 |
| TestPostgresFinalRollback | source_key 唯一约束失败回滚新列/数据；sprint alias 冲突回滚新事项/计数；sprint 降级回填与 issue unmerge |
| TestPostgresEventSequenceExistingColumns | 旧列已存在时仍正确回填排序和计数 |
| TestPostgresCLI | 实际命令入口 status/up/status/down，完整升级和降至 base；JSON 输出支持清单 87 项 |
| TestPostgresInitialPath | 原始分支/合并、早期链往返、0017 安全降级修复 |
| TestPostgres0016Through0020 | 稀疏 schema 条件索引、0016..0020 升降级；不再手工改写版本绕过 0017 |
| TestPostgresExtendedPath | 前轮已实现路径及衔接新增完整 head |

纯 Go 图/计划/覆盖、RQL 边界和未知实现拒绝测试通过；`go vet ./internal/migrate ./cmd/migrate` 通过。此前未变化的 0040、互斥、lineage、Unicode 标签、rank 等测试沿用上轮 PASS 证据，没有把旧证据写成这轮重跑。

复现本轮数据库 gates：

```sh
RDTOOLS_TEST_DATABASE_URL='postgres://...' go test -v ./internal/migrate ./cmd/migrate \
  -run 'TestPostgres(EmptyHead|HistoricalDataToHead|FinalRollback|EventSequenceExistingColumns|InitialPath|0016Through0020|ExtendedPath|CLI)$' -count=1
go test ./internal/migrate ./cmd/migrate
go vet ./internal/migrate ./cmd/migrate
```

未设置 `RDTOOLS_TEST_DATABASE_URL` 时 PostgreSQL 测试明确 skip；纯 Go 测试继续运行。测试通过证明上述路径与样例，不代表所有旧数据组合和生产环境已验收。

## 完整支持清单

以下 87 个 revision 均有升级、降级实现或原历史规定的数据拒降行为：

```text
01a4a4ac7091
07515559aad5
0834669afbeb
20260501_0001
20260502_0002
20260520_0003
20260619_0008
20260619_0009
20260628_0010
20260704_0011
20260707_0012
20260707_0013
20260713_0014
20260713_0015
20260713_0016
20260713_0017
20260728_0018
20260729_0019
20260729_0020
20260811_0021
20260812_0022
20260902_0023
20260928_0001
20260928_0002
20260928_0003
20260928_0004
20260928_0005
20260928_0006
20260928_0007
20260928_0008
20260928_0009
20260928_0010
20260928_0011
20260928_0012
20260928_0013
20260928_0014
20260928_0015
20260928_0016
20260928_0017
20260928_0018
20260928_0019
20260928_0020
20260928_0021
20260930_0022
20261001_0023
20261001_0024
20261001_0025
20261001_0026
20261001_0027
20261001_0028
20261001_0029
20261001_0030
20261001_0031
20261001_0032
20261001_0033
20261001_0034
20261001_0035
20261117_0040
20261120_0041
2c842cd56f54
4456bc8f455b
7c88e99a1b2c
82912096c108
856990c6b901
8d99f01b3a4d
9506556d8ed5
956d968d2bf6
95eb5776163b
9e00a12c4b5e
a07d15bd8a78
a7b3c9d1e5f2
a9fc4f038938
ad6d0209c56b
b59503809e3b
b8c4d0e2f6a3
bc1a2e4f5678
c3187ad460e2
ca7758022051
cd3b5f67890a
d072d200fff8
d47a61be209f
e19a42cf730b
e8d6179f2a43
ef4a7b890123
f21b84de906c
f2a3b4c5d6e7
f795d67bd431
fa17b30182ce
```
