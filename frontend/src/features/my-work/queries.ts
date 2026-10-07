import type { MyWorkGroupId } from './grouping';

// RQL queries behind the five "我的工作" groups. Every query is scoped to the
// signed-in user via currentUser(); the backend additionally enforces project
// visibility, so groups only span projects the user can see.
//
// Day boundaries use literal dates computed in the USER's local timezone
// (passed in by the caller) instead of startOfDay(): the backend evaluates
// startOfDay() on the server clock (UTC), which during e.g. UTC+8 mornings
// disagrees with the user's "today" by one day. "截止日期早于今天" must mean
// the user's today.
//
// The "我报告的" group needs 负责人不是我. In RQL `assignee != currentUser()`
// compiles to SQL `NOT IN`, which drops rows where owner_id is NULL — exactly
// the unassigned items the requirement wants to keep. RQL cannot express
// "assignee != me OR assignee IS EMPTY" as a single inequality, so that group
// is built from two queries combined on the frontend:
//   1) reporter = me, not done, assigned to someone else
//   2) reporter = me, not done, unassigned
// The two result sets are disjoint (one has an owner, one does not), so the
// page concatenates them before first-match dedup runs.
export interface MyWorkQuery {
  id: MyWorkGroupId;
  rql: string;
}

const ME = 'currentUser()';
const NOT_DONE = 'statusCategory != done';

/** Local midnight of `today` as an ISO datetime string for RQL literals. */
export function dayBoundary(date: Date, dayOffset = 0): string {
  const d = new Date(date.getFullYear(), date.getMonth(), date.getDate() + dayOffset);
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}T00:00:00`;
}

export function buildMyWorkQueries(today: Date = new Date()): MyWorkQuery[] {
  const start = dayBoundary(today);
  const weekEnd = dayBoundary(today, 7);
  return [
    {
      id: 'overdue',
      rql: `assignee = ${ME} AND ${NOT_DONE} AND due < "${start}" ORDER BY due ASC`,
    },
    {
      id: 'dueThisWeek',
      rql: `assignee = ${ME} AND ${NOT_DONE} AND due >= "${start}" AND due <= "${weekEnd}" ORDER BY due ASC`,
    },
    {
      id: 'inProgress',
      rql: `assignee = ${ME} AND statusCategory = in_progress`,
    },
    {
      id: 'todo',
      rql: `assignee = ${ME} AND statusCategory = todo`,
    },
    {
      id: 'reportedByMe',
      rql: `reporter = ${ME} AND ${NOT_DONE} AND assignee != ${ME}`,
    },
    {
      id: 'reportedByMe',
      rql: `reporter = ${ME} AND ${NOT_DONE} AND assignee IS EMPTY`,
    },
  ];
}
