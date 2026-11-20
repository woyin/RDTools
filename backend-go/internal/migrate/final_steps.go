package migrate

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
)

func init() {
	for _, id := range []string{"20260928_0014", "20260928_0015", "20260928_0016", "20260928_0017", "20260928_0018", "20260928_0019", "20260928_0020", "20260928_0021", "20260930_0022", "20261001_0023", "20261001_0025", "20261001_0026", "20261001_0027", "20261001_0028", "20261001_0029", "20261001_0030", "20261001_0031", "20261001_0032", "20261001_0033", "20261001_0034"} {
		if _, ok := steps[id]; ok {
			panic("duplicate final revision " + id)
		}
		steps[id] = finalStep(id)
	}
}
func finalStep(id string) step {
	return func(ctx context.Context, tx pgx.Tx, up bool) error {
		if up {
			switch id {
			case "20260928_0015":
				return dropRequirements(ctx, tx)
			case "20260928_0017":
				return dropIssues(ctx, tx)
			case "20260928_0018":
				if e := sprintMembership(ctx, tx, true); e != nil {
					return e
				}
			case "20260930_0022":
				return eventSequence(ctx, tx)
			}
		} else {
			switch id {
			case "20260928_0016":
				if e := unmergeIssues(ctx, tx); e != nil {
					return e
				}
			case "20261001_0027":
				if e := execSQL(ctx, tx, "LOCK TABLE gantt_task_mappings, gantt_dependency_mappings IN ACCESS EXCLUSIVE MODE"); e != nil {
					return e
				}
				if e := refuse(ctx, tx, "SELECT EXISTS(SELECT 1 FROM gantt_task_mappings) OR EXISTS(SELECT 1 FROM gantt_dependency_mappings)", "Cannot drop legacy Gantt mappings after migration; reconcile or forward-fix canonical WorkItem/Milestone data first."); e != nil {
					return e
				}
			}
		}
		if e := historicalDDL(ctx, tx, id, up); e != nil {
			return e
		}
		if !up {
			switch id {
			case "20260928_0018":
				return sprintMembership(ctx, tx, false)
			}
			return nil
		}
		switch id {
		case "20260928_0014":
			return mergeRequirements(ctx, tx)
		case "20260928_0016":
			return mergeIssues(ctx, tx)
		case "20260928_0019":
			return convertFilters(ctx, tx)
		case "20261001_0023":
			return seedWorkflow(ctx, tx)
		case "20261001_0027":
			return mapTimeline(ctx, tx)
		}
		return nil
	}
}
func dropRequirements(ctx context.Context, tx pgx.Tx) error {
	if e := assertCoverage(ctx, tx, "requirements", "requirement"); e != nil {
		return e
	}
	for _, table := range []string{"test_cases", "test_case_drafts", "sprint_items"} {
		if e := execSQL(ctx, tx, "DROP INDEX IF EXISTS "+pgx.Identifier{"ix_" + table + "_requirement_id"}.Sanitize()+"; ALTER TABLE "+table+" DROP COLUMN requirement_id"); e != nil {
			return e
		}
	}
	rows, e := records(ctx, tx, `SELECT c.conname FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname=current_schema() AND t.relname='issues' AND c.contype='f' AND c.confrelid='requirements'::regclass`)
	if e != nil {
		return e
	}
	for _, r := range rows {
		if e = execSQL(ctx, tx, "ALTER TABLE issues DROP CONSTRAINT "+pgx.Identifier{str(r["conname"])}.Sanitize()); e != nil {
			return e
		}
	}
	return execSQL(ctx, tx, "DROP TABLE requirements")
}
func eventSequence(ctx context.Context, tx pgx.Tx) error {
	for _, c := range [][3]string{{"projects", "event_sequence", "BIGINT NOT NULL DEFAULT '0'::bigint"}, {"activity_logs", "project_sequence", "BIGINT"}} {
		var exists bool
		if e := tx.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=$1 AND column_name=$2)", c[0], c[1]).Scan(&exists); e != nil {
			return e
		}
		if !exists {
			if e := execSQL(ctx, tx, "ALTER TABLE "+c[0]+" ADD COLUMN "+c[1]+" "+c[2]); e != nil {
				return e
			}
		}
	}
	if e := execSQL(ctx, tx, `WITH ranked AS(SELECT id,row_number() OVER(PARTITION BY project_id ORDER BY created_at,id) AS n FROM activity_logs WHERE project_id IS NOT NULL) UPDATE activity_logs a SET project_sequence=r.n FROM ranked r WHERE a.id=r.id;
 UPDATE projects p SET event_sequence=(SELECT max(project_sequence) FROM activity_logs a WHERE a.project_id=p.id) WHERE EXISTS(SELECT 1 FROM activity_logs a WHERE a.project_id=p.id);`); e != nil {
		return e
	}
	return historicalDDL(ctx, tx, "20260930_0022", true)
}
func seedWorkflow(ctx context.Context, tx pgx.Tx) error {
	projects, e := records(ctx, tx, "SELECT id FROM projects")
	if e != nil {
		return e
	}
	for _, p := range projects {
		for i, s := range [][3]string{{"needs_triage", "待整理", "todo"}, {"needs_review", "待评审", "todo"}, {"ready_for_planning", "待排期", "todo"}, {"in_progress", "进行中", "in_progress"}, {"needs_validation", "待验证", "in_progress"}, {"done", "已完成", "done"}, {"closed", "已关闭", "done"}} {
			if e = insertRecord(ctx, tx, "workflow_statuses", record{"id": uuid4(), "project_id": p["id"], "key": s[0], "name": s[1], "category": s[2], "position": (i + 1) * 10, "is_system": true, "is_active": true}); e != nil {
				return e
			}
		}
	}
	return nil
}
func sprintMembership(ctx context.Context, tx pgx.Tx, up bool) error {
	if !up {
		if e := execSQL(ctx, tx, `UPDATE sprint_items s SET title=coalesce(w.title,''),description=w.description,status=CASE w.status WHEN 'in_progress' THEN 'in_progress' WHEN 'needs_validation' THEN 'in_review' WHEN 'done' THEN 'done' WHEN 'closed' THEN 'done' ELSE 'todo' END,story_points=nullif(trunc(coalesce(w.story_points,0))::integer,0),item_type=CASE WHEN w.type='bug' THEN 'bug' WHEN coalesce(w.requirement_kind,'')<>'' THEN 'requirement' ELSE 'task' END FROM work_items w WHERE w.id=s.work_item_id;
 ALTER TABLE sprint_items ALTER COLUMN item_type DROP DEFAULT; ALTER TABLE sprint_items ALTER COLUMN title DROP DEFAULT; ALTER TABLE sprint_items ALTER COLUMN status DROP DEFAULT;`); e != nil {
			return e
		}
		return nil
	}
	rows, e := records(ctx, tx, "SELECT si.*,s.project_id FROM sprint_items si JOIN sprints s ON s.id=si.sprint_id WHERE si.work_item_id IS NULL ORDER BY s.project_id,si.created_at,si.id")
	if e != nil {
		return e
	}
	a, e := allocations(ctx, tx)
	if e != nil {
		return e
	}
	for _, r := range rows {
		p := str(r["project_id"])
		n, rank, e := allocate(a, p)
		if e != nil {
			return e
		}
		reporter := r["assignee_id"]
		if reporter == nil {
			reporter = nullable(a[p].owner)
		}
		status := map[string]string{"todo": "ready_for_planning", "in_progress": "in_progress", "in_review": "needs_validation", "done": "done"}[str(r["status"])]
		if status == "" {
			status = "ready_for_planning"
		}
		wi := uuid4()
		if e = insertRecord(ctx, tx, "work_items", record{"id": wi, "project_id": p, "number": n, "rank": rank, "title": r["title"], "description": r["description"], "type": "task", "status": status, "priority": "medium", "revision": 1, "owner_id": r["assignee_id"], "reporter_id": reporter, "story_points": r["story_points"], "source_summary": "sprint_item_migration", "created_at": r["created_at"], "updated_at": r["updated_at"], "clarification_questions": []any{}}); e != nil {
			return e
		}
		if e = insertRecord(ctx, tx, "work_item_key_aliases", record{"id": uuid4(), "key": fmt.Sprintf("%s-%d", a[p].key, n), "work_item_id": wi, "created_at": r["updated_at"], "updated_at": r["updated_at"]}); e != nil {
			return e
		}
		if e = updateRecord(ctx, tx, "sprint_items", record{"id": r["id"], "work_item_id": wi}); e != nil {
			return e
		}
	}
	if e = persistAllocations(ctx, tx, a); e != nil {
		return e
	}
	return execSQL(ctx, tx, `DELETE FROM sprint_items WHERE id IN(SELECT id FROM(SELECT id,row_number() OVER(PARTITION BY sprint_id,work_item_id ORDER BY created_at DESC,id DESC) n FROM sprint_items) r WHERE n>1);
 DELETE FROM sprint_items WHERE work_item_id IN(SELECT si.work_item_id FROM sprint_items si JOIN sprints s ON s.id=si.sprint_id WHERE s.status IN('planning','active') GROUP BY si.work_item_id HAVING count(*)>1) AND id NOT IN(SELECT id FROM(SELECT si.id,row_number() OVER(PARTITION BY si.work_item_id ORDER BY s.created_at DESC,s.id DESC,si.created_at DESC,si.id DESC) n FROM sprint_items si JOIN sprints s ON s.id=si.sprint_id WHERE s.status IN('planning','active')) r WHERE n=1);`)
}
