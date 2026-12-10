import { describe, expect, it } from 'vitest';
import {
  MY_WORK_GROUP_ORDER,
  MY_WORK_GROUP_TITLES,
  MY_WORK_MAX_ITEMS,
  emptyGroups,
  isOverdue,
  parseDay,
  priorityLabel,
  statusLabel,
  toDayString,
  toGroups,
  totalItems,
  type MyWorkGroupResult,
  type MyWorkItem,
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

describe('toGroups（截断显示 + total 为准）', () => {
  const rql = 'assignee = currentUser()';

  function result(id: MyWorkGroupResult['id'], count: number, total?: number): MyWorkGroupResult {
    const items: MyWorkItem[] = Array.from({ length: count }, (_, i) => item(`${id}-${i}`));
    return { id, rql, items, total: total ?? count };
  }

  it('total 大于显示条数：只保留前 50 条，total 原样保留', () => {
    const groups = toGroups([result('todo', 57, 57)]);
    expect(groups.todo.items).toHaveLength(MY_WORK_MAX_ITEMS);
    expect(groups.todo.items[0].id).toBe('todo-0');
    expect(groups.todo.total).toBe(57);
    expect(groups.todo.rql).toBe(rql);
  });

  it('未超过 50 条时全量保留', () => {
    const groups = toGroups([result('overdue', 3)]);
    expect(groups.overdue.items).toHaveLength(3);
    expect(groups.overdue.total).toBe(3);
  });

  it('totalItems 汇总各组接口 total（分组互斥，总和即整体数量）', () => {
    const groups = toGroups([
      result('overdue', 50, 120),
      result('dueThisWeek', 2),
      result('inProgress', 0, 7),
      result('todo', 0, 0),
      result('reportedByMe', 1, 9),
    ]);
    expect(totalItems(groups)).toBe(120 + 2 + 7 + 0 + 9);
  });

  it('空结果返回全零分组', () => {
    const groups = toGroups([]);
    expect(groups).toEqual(emptyGroups());
    expect(totalItems(groups)).toBe(0);
  });
});

describe('各组 RQL 互斥（真值表：任意事项至多落在一个分组）', () => {
  // 把 buildMyWorkQueries 生成的 RQL 子集编译成可执行的谓词，直接对
  // “超过一页也不会分错组”做穷举验证，而不是只锁字符串。
  interface EvalItem {
    assignee: 'me' | 'other' | null;
    reporter: 'me' | 'other';
    statusCategory: string;
    due: string | null; // 'YYYY-MM-DD' 或 null
  }

  type Tok = { t: string; v: string };

  function tokenize(rql: string): Tok[] {
    const s = rql.replace(/ORDER BY.*$/i, '');
    const toks: Tok[] = [];
    let i = 0;
    while (i < s.length) {
      const c = s[i];
      if (/\s/.test(c)) { i += 1; continue; }
      if (c === '(' || c === ')') { toks.push({ t: c, v: c }); i += 1; continue; }
      if (c === '"') {
        const end = s.indexOf('"', i + 1);
        toks.push({ t: 'str', v: s.slice(i + 1, end) });
        i = end + 1;
        continue;
      }
      const two = s.slice(i, i + 2);
      if (two === '>=' || two === '<=' || two === '!=') { toks.push({ t: two, v: two }); i += 2; continue; }
      if (c === '=' || c === '>' || c === '<') { toks.push({ t: c, v: c }); i += 1; continue; }
      const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(s.slice(i));
      if (m) { toks.push({ t: 'word', v: m[0] }); i += m[0].length; continue; }
      throw new Error(`无法分词: ${s.slice(i)}`);
    }
    return toks;
  }

  function compile(rql: string): (item: EvalItem) => boolean {
    const toks = tokenize(rql);
    let pos = 0;
    const peek = () => toks[pos];
    const eat = (t: string) => {
      const tok = toks[pos];
      if (!tok || tok.t !== t) throw new Error(`期望 ${t}，实际 ${tok?.v ?? 'EOF'} @${pos}`);
      pos += 1;
      return tok;
    };

    // comparison 值：currentUser()、裸词（statusCategory）或字符串字面量（日期取前 10 位比较）。
    const parseValue = (): string => {
      const tok = peek();
      if (tok?.t === 'word' && tok.v === 'currentUser') {
        eat('word'); eat('('); eat(')');
        return 'me';
      }
      if (tok?.t === 'word') return eat('word').v;
      return eat('str').v.slice(0, 10);
    };

    const evalComparison = (field: string, op: string, value: string): Pred => {
      const actual = field === 'due' ? (item: EvalItem) => item.due
        : field === 'assignee' ? (item: EvalItem) => item.assignee
        : field === 'reporter' ? (item: EvalItem) => item.reporter
        : (item: EvalItem) => item.statusCategory;
      // assignee 的 != 编译为 SQL NOT IN：NULL 行不匹配（见 queries.ts 说明）。
      switch (op) {
        case '=': return (i) => actual(i) === value;
        case '!=': return (i) => actual(i) !== null && actual(i) !== value;
        case '>': return (i) => actual(i) !== null && (actual(i) as string) > value;
        case '>=': return (i) => actual(i) !== null && (actual(i) as string) >= value;
        case '<': return (i) => actual(i) !== null && (actual(i) as string) < value;
        case '<=': return (i) => actual(i) !== null && (actual(i) as string) <= value;
        default: throw new Error(`不支持的操作符 ${op}`);
      }
    };

    type Pred = (i: EvalItem) => boolean;

    function parsePrimary(): Pred {
      if (peek()?.t === '(') {
        eat('(');
        const inner = parseOr();
        eat(')');
        return inner;
      }
      const field = eat('word').v;
      const opTok = peek();
      if (opTok?.t === 'word' && opTok.v === 'IS') {
        eat('word'); eat('word'); // IS EMPTY
        const isEmpty = field === 'due'
          ? (i: EvalItem) => i.due === null
          : (i: EvalItem) => i.assignee === null;
        return isEmpty;
      }
      const op = opTok ? eat(opTok.t).t : '';
      return evalComparison(field, op, parseValue());
    }

    function parseNot(): Pred {
      if (peek()?.t === 'word' && peek().v === 'NOT') {
        eat('word');
        const inner = parseNot();
        return (i) => !inner(i);
      }
      return parsePrimary();
    }

    function parseAnd(): Pred {
      let left = parseNot();
      while (peek()?.t === 'word' && peek().v === 'AND') {
        eat('word');
        const right = parseNot();
        const l = left;
        left = (i) => l(i) && right(i);
      }
      return left;
    }

    function parseOr(): Pred {
      let left = parseAnd();
      while (peek()?.t === 'word' && peek().v === 'OR') {
        eat('word');
        const right = parseAnd();
        const l = left;
        left = (i) => l(i) || right(i);
      }
      return left;
    }

    const pred = parseOr();
    if (pos !== toks.length) throw new Error(`有剩余 token @${pos}`);
    return pred;
  }

  const today = new Date(2026, 1, 10); // 2026-02-10
  const compiled = buildMyWorkQueries(today).map((q) => ({ id: q.id, match: compile(q.rql) }));

  const dueSamples = ['2026-02-09', '2026-02-10', '2026-02-13', '2026-02-17', '2026-02-18', null];
  const categories = ['todo', 'in_progress', 'done'];
  const assignees: Array<'me' | 'other' | null> = ['me', 'other', null];
  const reporters: Array<'me' | 'other'> = ['me', 'other'];

  it('穷举组合：每个事项至多匹配一个分组（截断到第二页也不会分错组）', () => {
    const conflicts: string[] = [];
    for (const reporter of reporters) {
      for (const assignee of assignees) {
        for (const statusCategory of categories) {
          for (const due of dueSamples) {
            const evalItem: EvalItem = { assignee, reporter, statusCategory, due };
            const hits = compiled.filter(({ match }) => match(evalItem)).map(({ id }) => id);
            if (hits.length > 1) {
              conflicts.push(`${JSON.stringify(evalItem)} -> ${hits.join(',')}`);
            }
          }
        }
      }
    }
    expect(conflicts).toEqual([]);
  });

  it('代表性边界：逾期+进行中只在已逾期，本周+待开始只在本周，无截止照旧归组', () => {
    const hitsOf = (evalItem: EvalItem) => compiled.filter(({ match }) => match(evalItem)).map(({ id }) => id);
    expect(hitsOf({ assignee: 'me', reporter: 'me', statusCategory: 'in_progress', due: '2026-02-09' })).toEqual(['overdue']);
    expect(hitsOf({ assignee: 'me', reporter: 'me', statusCategory: 'todo', due: '2026-02-13' })).toEqual(['dueThisWeek']);
    expect(hitsOf({ assignee: 'me', reporter: 'me', statusCategory: 'in_progress', due: null })).toEqual(['inProgress']);
    expect(hitsOf({ assignee: 'me', reporter: 'me', statusCategory: 'todo', due: '2026-02-18' })).toEqual(['todo']);
    // 我报告 + 他人负责 + 已逾期：只在“我报告的”，不再与已逾期重叠。
    expect(hitsOf({ assignee: 'other', reporter: 'me', statusCategory: 'todo', due: '2026-02-09' })).toEqual(['reportedByMe']);
    // 我报告 + 未分配：NOT IN 丢 NULL 的缺口由 IS EMPTY 补上。
    expect(hitsOf({ assignee: null, reporter: 'me', statusCategory: 'todo', due: null })).toEqual(['reportedByMe']);
    // 已完成的事项不属于任何分组。
    expect(hitsOf({ assignee: 'me', reporter: 'me', statusCategory: 'done', due: '2026-02-09' })).toEqual([]);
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

  it('五条查询，日期边界用用户本地日期字面量（而非服务器时区的 startOfDay）', () => {
    const queries = buildMyWorkQueries(today);
    expect(queries).toHaveLength(5);
    expect(queries[0].rql).toBe('assignee = currentUser() AND statusCategory != done AND due < "2026-02-10T00:00:00" ORDER BY due ASC');
    expect(queries[1].rql).toBe('assignee = currentUser() AND statusCategory != done AND due >= "2026-02-10T00:00:00" AND due <= "2026-02-17T00:00:00" ORDER BY due ASC');
  });

  it('进行中/待开始排除已逾期与本周到期（互斥条件落在 RQL 内，不靠前端去重）', () => {
    const queries = buildMyWorkQueries(today);
    expect(queries[2].rql).toBe('assignee = currentUser() AND statusCategory = in_progress AND (due IS EMPTY OR due > "2026-02-17T00:00:00")');
    expect(queries[3].rql).toBe('assignee = currentUser() AND statusCategory = todo AND (due IS EMPTY OR due > "2026-02-17T00:00:00")');
  });

  it('“我报告的”用单条查询保留未分配事项（NOT IN 丢 NULL 由 IS EMPTY 补齐）', () => {
    const queries = buildMyWorkQueries(today);
    expect(queries[4].rql).toBe('reporter = currentUser() AND statusCategory != done AND (assignee != currentUser() OR assignee IS EMPTY)');
  });

  it('dayBoundary 跨月/跨年正确', () => {
    expect(dayBoundary(new Date(2026, 0, 31), 1)).toBe('2026-02-01T00:00:00');
    expect(dayBoundary(new Date(2025, 11, 31), 1)).toBe('2026-01-01T00:00:00');
  });
});

describe('分组定义单一来源（结构特征）', () => {
  it('组顺序是展示契约', () => {
    expect(MY_WORK_GROUP_ORDER).toEqual(['overdue', 'dueThisWeek', 'inProgress', 'todo', 'reportedByMe']);
  });

  it('emptyGroups() 的键顺序与组顺序一致，每组都是空的 rql/items/total', () => {
    const groups = emptyGroups();
    expect(Object.keys(groups)).toEqual(MY_WORK_GROUP_ORDER);
    for (const id of MY_WORK_GROUP_ORDER) {
      expect(groups[id]).toEqual({ rql: '', items: [], total: 0 });
    }
  });

  it('emptyGroups() 每次返回互相独立的分组（改一组不影响另一组和下一次调用）', () => {
    const first = emptyGroups();
    first.todo.items.push(item('x'));
    first.todo.total = 9;
    expect(first.overdue.total).toBe(0);
    expect(first.overdue.items).toHaveLength(0);
    expect(emptyGroups().todo).toEqual({ rql: '', items: [], total: 0 });
  });

  it('toGroups 只覆盖返回的组，其余组保持默认值', () => {
    const groups = toGroups([{ id: 'inProgress', rql: 'statusCategory = in_progress', items: [item('1')], total: 4 }]);
    expect(groups.inProgress).toEqual({ rql: 'statusCategory = in_progress', items: [item('1')], total: 4 });
    expect(groups.overdue).toEqual({ rql: '', items: [], total: 0 });
    expect(totalItems(groups)).toBe(4);
  });

  it('分组标题与状态/优先级标签是展示契约', () => {
    expect(MY_WORK_GROUP_TITLES).toEqual({
      overdue: '已逾期',
      dueThisWeek: '本周到期',
      inProgress: '进行中',
      todo: '待开始',
      reportedByMe: '我报告的',
    });
    expect(statusLabel('needs_validation')).toBe('待验证');
    expect(statusLabel('unknown_status')).toBe('unknown_status');
    expect(priorityLabel('critical')).toBe('紧急');
    expect(priorityLabel('unknown_priority')).toBe('unknown_priority');
  });
});
