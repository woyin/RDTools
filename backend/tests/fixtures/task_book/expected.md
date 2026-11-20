# RD-7 任务书导出

- key: RD-7
- revision: 3
- type: requirement
- status: ready_for_planning
- priority: high
- owner: 林责
- sprint: Sprint 12 (2026-01-05 ~ 2026-01-16)
- parent: RD-6 父事项
- labels: backend, 验收

## 目标

支持按 id 导出 Markdown 任务书。
第二行原样保留：不做转义。

## 来源范围与约束

仅只读；不写审计。

## 验收标准

导出正文逐字节稳定。

### 验收项

- [a1] 末尾恰好一个换行
- [a2] 返回 text/markdown

## 未决问题

- 是否需要 by-key 导出？
- revision 冲突返回 409？

## 依赖

- blocks: RD-8 被阻塞事项
- blocked_by: RD-5 前置事项
