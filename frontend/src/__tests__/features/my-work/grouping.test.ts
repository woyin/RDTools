import { describe, expect, it } from 'vitest';
import {
  dedupeByFirstMatch,
  emptyGroups,
  isOverdue,
  parseDay,
  toDayString,
} from '../../../features/my-work/grouping';
import { buildMyWorkQueries, dayBoundary } from '../../../features/my-work/queries';

function item(id: string, overrides: Partial<{ key: string; title: string; status: string; priority: string; due_date: string | null; project_id: string }> = {}) {
  return {
    id,
    key: overrides.key ?? `PROJ-${id}`,
    title: overrides.title ?? `事项 ${id}`,
    status: overrides.status ?? 'needs_triage',
    priority: overrides.priority ?? 'medium',
    due_date: overrides.due_date !== undefined ? overrides.due_date : null,
    project_id: overrides.project_id ?? 'p1',
  };
}

describe('dedupeByFirstMatch（分组 + 去重）', () => {
  it('每个事项只出现在第一个匹配的分组中', () => {
    const a = item('a', { due_date: '2026-02-01' }); // 逾期
    const b = item('b', { due_date: '2026-02-10' }); // 本周
    const groups = dedupeByFirstMatch([
      { id: 'overdue', items: [a, b] },           // b 同时被逾期查询返回（边界重叠时）
      { id: 'dueThisWeek', items: [b, a] },
      { id: 'inProgress', items: [] },
      { id: 'todo', items: [a] },                 // a 已被逾期组认领
      { id: 'reportedByMe', items: [] },
    ]);
    expect(groups.overdue.map((i) => i.id)).toEqual(['a', 'b']);
    expect(groups.dueThisWeek).toEqual([]);
    expect(groups.todo).toEqual([]);
  });

  it('首个出现顺序决定组内排序，重复项不产生第二份', () => {
    const x = item('x');
    const y = item('y');
    const groups = dedupeByFirstMatch([
      { id: 'inProgress', items: [x] },
      { id: 'reportedByMe', items: [x, y] },
    ]);
    expect(groups.inProgress).toEqual([x]);
    expect(groups.reportedByMe.map((i) => i.id)).toEqual(['y']);
    expect(groups.overdue).toEqual([]);
    expect(groups.dueThisWeek).toEqual([]);
    expect(groups.todo).toEqual([]);
  });

  it('空结果集返回五个空分组', () => {
    const groups = dedupeByFirstMatch([
      { id: 'overdue', items: [] },
      { id: 'dueThisWeek', items: [] },
      { id: 'inProgress', items: [] },
      { id: 'todo', items: [] },
      { id: 'reportedByMe', items: [] },
    ]);
    expect(groups).toEqual(emptyGroups());
  });
});

describe('isOverdue（逾期判断与跨天边界）', () => {
  const today = parseDay('2026-02-10');

  it('昨天 = 逾期', () => {
    expect(isOverdue('2026-02-09', today)).toBe(true);
  });

  it('今天 = 不逾期（当天到期不算逾期）', () => {
    expect(isOverdue('2026-02-10', today)).toBe(false);
  });

  it('明天 = 不逾期', () => {
    expect(isOverdue('2026-02-11', today)).toBe(false);
  });

  it('无截止日期 = 不逾期', () => {
    expect(isOverdue(null, today)).toBe(false);
    expect(isOverdue(undefined, today)).toBe(false);
  });

  it('跨月边界：1月31日相对2月1日为逾期', () => {
    expect(isOverdue('2026-01-31', parseDay('2026-02-01'))).toBe(true);
    expect(isOverdue('2026-02-01', parseDay('2026-02-01'))).toBe(false);
  });

  it('跨年边界：12月31日相对1月1日为逾期', () => {
    expect(isOverdue('2025-12-31', parseDay('2026-01-01'))).toBe(true);
  });

  it('parseDay/toDayString 往返保持本地日期', () => {
    expect(toDayString(parseDay('2026-02-10'))).toBe('2026-02-10');
    // 不受 UTC 偏移影响（本地午夜解析，而非 UTC）。
    expect(parseDay('2026-02-10').getDate()).toBe(10);
  });
});

describe('buildMyWorkQueries（RQL 组合契约）', () => {
  const today = new Date(2026, 1, 10); // 2026-02-10 本地午夜

  it('日期边界用用户本地日期字面量（而非服务器时区的 startOfDay）', () => {
    const queries = buildMyWorkQueries(today);
    expect(queries[0].rql).toBe('assignee = currentUser() AND statusCategory != done AND due < "2026-02-10T00:00:00" ORDER BY due ASC');
    expect(queries[1].rql).toBe('assignee = currentUser() AND statusCategory != done AND due >= "2026-02-10T00:00:00" AND due <= "2026-02-17T00:00:00" ORDER BY due ASC');
  });

  it('前四组都是“负责人是我”', () => {
    const queries = buildMyWorkQueries(today);
    expect(queries[2].rql).toBe('assignee = currentUser() AND statusCategory = in_progress');
    expect(queries[3].rql).toBe('assignee = currentUser() AND statusCategory = todo');
  });

  it('“我报告的”拆成两条查询以保留未分配事项（NOT IN 会丢 NULL）', () => {
    const reported = buildMyWorkQueries(today).filter((q) => q.id === 'reportedByMe');
    expect(reported).toHaveLength(2);
    expect(reported[0].rql).toBe('reporter = currentUser() AND statusCategory != done AND assignee != currentUser()');
    expect(reported[1].rql).toBe('reporter = currentUser() AND statusCategory != done AND assignee IS EMPTY');
  });

  it('dayBoundary 跨月/跨年正确', () => {
    expect(dayBoundary(new Date(2026, 0, 31), 1)).toBe('2026-02-01T00:00:00');
    expect(dayBoundary(new Date(2025, 11, 31), 1)).toBe('2026-01-01T00:00:00');
  });
});
