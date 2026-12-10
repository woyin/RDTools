// 我的工作 (My Work): pure grouping/display logic shared by the page and tests.
//
// Group membership is decided entirely by the backend RQL queries (see
// queries.ts), which are mutually exclusive — an item can match at most one
// group no matter how many pages of results each group has. The frontend
// never deduplicates: it only caps how many items are DISPLAYED per group
// and takes the authoritative count from the API `total`.

// Single source of truth for group ids and display titles. Order here is the
// display order, the MyWorkGroupId union, and the key order of emptyGroups(),
// so adding a group in one place cannot leave ids, order, titles or empty
// defaults out of sync.
const MY_WORK_GROUPS = [
  { id: 'overdue', title: '已逾期' },
  { id: 'dueThisWeek', title: '本周到期' },
  { id: 'inProgress', title: '进行中' },
  { id: 'todo', title: '待开始' },
  { id: 'reportedByMe', title: '我报告的' },
] as const;

export type MyWorkGroupId = (typeof MY_WORK_GROUPS)[number]['id'];

export const MY_WORK_GROUP_ORDER: MyWorkGroupId[] = MY_WORK_GROUPS.map((group) => group.id);

export const MY_WORK_GROUP_TITLES: Record<MyWorkGroupId, string> = Object.fromEntries(
  MY_WORK_GROUPS.map((group) => [group.id, group.title]),
) as Record<MyWorkGroupId, string>;

export interface MyWorkItem {
  id: string;
  key: string | null;
  title: string;
  status: string;
  priority: string;
  due_date: string | null;
  project_id: string | null;
}

/** 每组最多显示的条数；超出部分以“共 N 条，查看全部”入口指向搜索页。 */
export const MY_WORK_MAX_ITEMS = 50;

/** One group's display data: capped items, authoritative total, and the RQL
 * behind the group (used by the “查看全部” link to the item search page). */
export interface MyWorkGroupData {
  rql: string;
  items: MyWorkItem[];
  total: number;
}

export type MyWorkGroups = Record<MyWorkGroupId, MyWorkGroupData>;

export interface MyWorkGroupResult {
  id: MyWorkGroupId;
  rql: string;
  items: MyWorkItem[];
  total: number;
}

// Cap the displayed items; keep the API total as the authoritative count.
export function toGroups(results: MyWorkGroupResult[]): MyWorkGroups {
  const groups = emptyGroups();
  for (const { id, rql, items, total } of results) {
    groups[id] = { rql, items: items.slice(0, MY_WORK_MAX_ITEMS), total };
  }
  return groups;
}

export function emptyGroups(): MyWorkGroups {
  // One fresh object per group, in MY_WORK_GROUPS order.
  return Object.fromEntries(
    MY_WORK_GROUPS.map(({ id }): [MyWorkGroupId, MyWorkGroupData] => [id, { rql: '', items: [], total: 0 }]),
  ) as MyWorkGroups;
}

export function totalItems(groups: MyWorkGroups): number {
  return MY_WORK_GROUP_ORDER.reduce((sum, id) => sum + groups[id].total, 0);
}

// 'YYYY-MM-DD' -> local midnight. Keeps day arithmetic timezone-stable.
export function parseDay(value: string): Date {
  const [y, m, d] = value.slice(0, 10).split('-').map(Number);
  return new Date(y, (m ?? 1) - 1, d ?? 1);
}

export function toDayString(date: Date): string {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, '0');
  const d = String(date.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

// Presentation rule for the red due date: strictly before today.
export function isOverdue(dueDate: string | null | undefined, today: Date): boolean {
  if (!dueDate) return false;
  const due = parseDay(dueDate);
  const dayStart = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  return due.getTime() < dayStart.getTime();
}

export const STATUS_LABELS: Record<string, string> = {
  needs_triage: '待整理',
  needs_review: '待评审',
  ready_for_planning: '待排期',
  in_progress: '进行中',
  needs_validation: '待验证',
  done: '已完成',
  closed: '已关闭',
};

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status;
}

export const PRIORITY_LABELS: Record<string, string> = {
  critical: '紧急',
  high: '高',
  medium: '中',
  low: '低',
};

export function priorityLabel(priority: string): string {
  return PRIORITY_LABELS[priority] ?? priority;
}
