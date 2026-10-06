import type { MyWorkGroupId } from './grouping';

// RQL queries behind the five "我的工作" groups. Every query is scoped to the
// signed-in user via currentUser(); the backend additionally enforces project
// visibility, so groups only span projects the user can see.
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

export function buildMyWorkQueries(): MyWorkQuery[] {
  return [
    {
      id: 'overdue',
      rql: `assignee = ${ME} AND ${NOT_DONE} AND due < startOfDay() ORDER BY due ASC`,
    },
    {
      id: 'dueThisWeek',
      rql: `assignee = ${ME} AND ${NOT_DONE} AND due >= startOfDay() AND due <= startOfDay(7d) ORDER BY due ASC`,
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
