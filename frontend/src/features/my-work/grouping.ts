// 我的工作 (My Work): pure grouping/display logic shared by the page and tests.
//
// Group membership is decided by the backend RQL queries (see queries.ts) —
// the server filters by startOfDay() so "overdue" and "due this week" follow
// one authoritative clock. The frontend only has to (a) place each item in
// the FIRST group that returned it and (b) decide whether a due date is
// overdue for the red-date presentation.

export type MyWorkGroupId =
  | 'overdue'
  | 'dueThisWeek'
  | 'inProgress'
  | 'todo'
  | 'reportedByMe';

export const MY_WORK_GROUP_ORDER: MyWorkGroupId[] = [
  'overdue',
  'dueThisWeek',
  'inProgress',
  'todo',
  'reportedByMe',
];

export const MY_WORK_GROUP_TITLES: Record<MyWorkGroupId, string> = {
  overdue: '已逾期',
  dueThisWeek: '本周到期',
  inProgress: '进行中',
  todo: '待开始',
  reportedByMe: '我报告的',
};

export interface MyWorkItem {
  id: string;
  key: string | null;
  title: string;
  status: string;
  priority: string;
  due_date: string | null;
  project_id: string | null;
}

export type MyWorkGroups = Record<MyWorkGroupId, MyWorkItem[]>;

// Place every item into the first group whose result list contains it.
// Later groups must not re-show an item that an earlier group already claimed.
export function dedupeByFirstMatch(
  groupResults: Array<{ id: MyWorkGroupId; items: MyWorkItem[] }>,
): MyWorkGroups {
  const claimed = new Set<string>();
  const groups = emptyGroups();
  for (const { id, items } of groupResults) {
    for (const item of items) {
      if (claimed.has(item.id)) continue;
      claimed.add(item.id);
      groups[id].push(item);
    }
  }
  return groups;
}

export function emptyGroups(): MyWorkGroups {
  return {
    overdue: [],
    dueThisWeek: [],
    inProgress: [],
    todo: [],
    reportedByMe: [],
  };
}

export function totalItems(groups: MyWorkGroups): number {
  return MY_WORK_GROUP_ORDER.reduce((sum, id) => sum + groups[id].length, 0);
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
