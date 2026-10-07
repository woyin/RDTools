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
// The five queries are MUTUALLY EXCLUSIVE by construction, so the page does
// not deduplicate on the frontend: membership is a per-item property of the
// predicates, never of which slice of results happened to be fetched. Even
// when a group is truncated to the first page (the page shows at most 50
// items per group), an item can never land in the wrong group.
//   overdue ∩ dueThisWeek = ∅     due < start  vs  start <= due <= weekEnd
//   dueThisWeek ∩ inProgress/todo = ∅   due <= weekEnd  vs  due IS EMPTY OR due > weekEnd
//   inProgress ∩ todo = ∅         statusCategory equality
//   reportedByMe ∩ (1-4) = ∅      assignee = me  vs  NOT assignee = me (incl. empty)
//
// "我报告的" needs 负责人不是我. `assignee != currentUser()` compiles to SQL
// NOT IN, which drops rows where owner_id is NULL — exactly the unassigned
// items the requirement wants to keep — so the group query ORs in
// `assignee IS EMPTY` (the two disjuncts are disjoint by construction and
// their union is "not assigned to me").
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
      // 排除已逾期与本周到期的事项：那些由前两组负责。
      id: 'inProgress',
      rql: `assignee = ${ME} AND statusCategory = in_progress AND (due IS EMPTY OR due > "${weekEnd}")`,
    },
    {
      id: 'todo',
      rql: `assignee = ${ME} AND statusCategory = todo AND (due IS EMPTY OR due > "${weekEnd}")`,
    },
    {
      id: 'reportedByMe',
      rql: `reporter = ${ME} AND ${NOT_DONE} AND (assignee != ${ME} OR assignee IS EMPTY)`,
    },
  ];
}
