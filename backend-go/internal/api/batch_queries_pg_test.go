package api

import (
	"context"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// metricHistory writes one status_changed audit row for a work item.
func metricHistory(t *testing.T, h *aiHarness, item, changes, at string) {
	t.Helper()
	if _, err := h.Pool.Exec(context.Background(), `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,created_at) VALUES(gen_random_uuid(),$1::uuid,'status_changed','work_item',$2,$3,$4::timestamp)`, h.UserID, item, changes, at); err != nil {
		t.Fatal(err)
	}
}

func TestMetricCycleTimesPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	var reopened, started, encoded string
	for _, item := range []*string{&reopened, &started, &encoded} {
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'cycle','task','done','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, h.ProjectID, h.UserID).Scan(item); err != nil {
			t.Fatal(err)
		}
	}
	// Ten hours from the first in_progress to done.
	metricHistory(t, h, h.ItemID, `{"new_value":"in_progress"}`, "2026-01-01 08:00")
	metricHistory(t, h, h.ItemID, `{"new":"done"}`, "2026-01-01 18:00")
	// A done before any in_progress does not start the clock; the later reopen does.
	metricHistory(t, h, reopened, `{"new_value":"done"}`, "2026-01-01 10:00")
	metricHistory(t, h, reopened, `{"new_value":"in_progress"}`, "2026-01-02 08:00")
	metricHistory(t, h, reopened, `{"new_value":"closed"}`, "2026-01-02 20:00")
	// Started but never finished.
	metricHistory(t, h, started, `{"new_value":"in_progress"}`, "2026-01-03 08:00")
	// A changes value stored as a JSON string of the JSON object.
	metricHistory(t, h, encoded, `"{\"new_value\":\"in_progress\"}"`, "2026-01-03 08:00")
	metricHistory(t, h, encoded, `"{\"new\":\"done\"}"`, "2026-01-03 12:00")

	times, err := h.Server.store.MetricCycleTimes(ctx, []string{h.ItemID, reopened, started, encoded})
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]float64{h.ItemID: 10, reopened: 12, encoded: 4}
	if len(times) != len(want) {
		t.Fatalf("cycle times: %v", times)
	}
	for id, hours := range want {
		if times[id] != hours {
			t.Fatalf("item %s: cycle time %v, want %v (all: %v)", id, times[id], hours, times)
		}
	}
	if hours, err := h.Server.store.MetricCycleTime(ctx, started); err != nil || hours != nil {
		t.Fatalf("unfinished item: %v %v", hours, err)
	}
	if hours, err := h.Server.store.MetricCycleTime(ctx, h.ItemID); err != nil || hours == nil || *hours != 10 {
		t.Fatalf("single item: %v %v", hours, err)
	}
}

func TestVersionReportCountsPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	// project_versions does not cascade from projects, so the harness cannot remove it.
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM work_item_versions WHERE version_id IN (SELECT id FROM project_versions WHERE project_id=$1::uuid)`, `DELETE FROM project_versions WHERE project_id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), sql, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	var fixed, linked, empty string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),'fixed','task','done','medium','[]'::json,$1::uuid,$2::uuid) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&fixed); err != nil {
		t.Fatal(err)
	}
	suffix := harnessSuffix(t)
	for name, dest := range map[string]*string{"linked-" + suffix: &linked, "empty-" + suffix: &empty} {
		if err := h.Pool.QueryRow(ctx, `INSERT INTO project_versions(id,project_id,name) VALUES(gen_random_uuid(),$1::uuid,$2) RETURNING id::text`, h.ProjectID, name).Scan(dest); err != nil {
			t.Fatal(err)
		}
	}
	for _, item := range []string{h.ItemID, fixed} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_versions(id,work_item_id,version_id,version_type) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'fix')`, item, linked); err != nil {
			t.Fatal(err)
		}
	}
	// An affects link is not a fix item.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_versions(id,work_item_id,version_id,version_type) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'affects')`, fixed, linked); err != nil {
		t.Fatal(err)
	}
	report, err := h.Server.store.VersionReport(ctx, h.ProjectID)
	if err != nil {
		t.Fatal(err)
	}
	byID := map[string]store.VersionDocument{}
	for _, v := range report {
		byID[v["version_id"].(string)] = v
	}
	if len(byID) != 2 {
		t.Fatalf("versions: %v", report)
	}
	if v := byID[linked]; v["total_fix_items"] != 2 || v["completed_fix_items"] != 1 || v["completion_pct"] != 50.0 {
		t.Fatalf("linked version: %v", v)
	}
	if breakdown := byID[linked]["status_breakdown"].(map[string]int); len(breakdown) != 2 || breakdown["done"] != 1 || breakdown["needs_triage"] != 1 {
		t.Fatalf("status breakdown: %v", breakdown)
	}
	if v := byID[empty]; v["total_fix_items"] != 0 || v["completion_pct"] != 0.0 || len(v["status_breakdown"].(map[string]int)) != 0 {
		t.Fatalf("version without fix items: %v", v)
	}
}

func TestGanttDependencyBlockerDonePG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	// work_item_links does not cascade from work_items, so the harness cannot remove it.
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM work_item_links WHERE source_id IN (SELECT id FROM work_items WHERE project_id=$1::uuid) OR target_id IN (SELECT id FROM work_items WHERE project_id=$1::uuid)`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	// A project status in the done category must count like the built-in done.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO workflow_statuses(id,project_id,key,name,category,position,is_system,is_active) VALUES(gen_random_uuid(),$1::uuid,'shipped','Shipped','done',99,false,true)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	// Blockers by status: two done categories and one still in progress.
	blockers := map[string]float64{"done": 1, "shipped": 1, "in_progress": 0}
	taskOf := func(title string) string {
		var task string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO gantt_tasks(id,project_id,title,task_type,status,progress,sort_order) VALUES(gen_random_uuid(),$1::uuid,$2,'task','not_started',0,0) RETURNING id::text`, h.ProjectID, title).Scan(&task); err != nil {
			t.Fatal(err)
		}
		return task
	}
	mapTask := func(task, item string) {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO gantt_task_mappings(id,project_id,legacy_task_id,target_entity_type,target_entity_id,mapping_status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'work_item',$3::uuid,'mapped_with_notes')`, h.ProjectID, task, item); err != nil {
			t.Fatal(err)
		}
	}
	target := taskOf("target")
	mapTask(target, h.ItemID)
	predecessors := map[string]float64{}
	for status, want := range blockers {
		var item string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),$1,'task',$2,'medium','[]'::json,$3::uuid,$4::uuid) RETURNING id::text`, "blocker "+status, status, h.ProjectID, h.UserID).Scan(&item); err != nil {
			t.Fatal(err)
		}
		task := taskOf("blocker " + status)
		mapTask(task, item)
		predecessors[task] = want
		if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type,created_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'blocks',now())`, item, h.ItemID); err != nil {
			t.Fatal(err)
		}
	}
	timeline := wikiObject(t, h, "GET", "/api/v1/gantt/projects/"+h.ProjectID+"/timeline", nil, 200)
	done := map[string]any{}
	for _, d := range timeline["dependencies"].([]any) {
		dep := d.(map[string]any)
		if dep["origin"] == "work_item_link" {
			if dep["successor_id"] != target {
				t.Fatalf("unexpected successor: %v", dep)
			}
			done[dep["predecessor_id"].(string)] = dep["blocker_done"]
		}
	}
	if len(done) != len(predecessors) {
		t.Fatalf("dependencies: %v", timeline["dependencies"])
	}
	for task, want := range predecessors {
		if done[task] != want {
			t.Fatalf("blocker %s: blocker_done %v, want %v (all: %v)", task, done[task], want, done)
		}
	}
}
