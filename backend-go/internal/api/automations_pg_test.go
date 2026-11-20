package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestAutomationsLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterAutomationsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Cleanup(func() {
		for _, query := range []string{
			`DELETE FROM notifications WHERE project_id=$1::uuid`,
			`DELETE FROM automation_runs WHERE rule_id IN (SELECT id FROM automation_rules WHERE project_id=$1::uuid)`,
			`DELETE FROM automation_rules WHERE project_id=$1::uuid`,
			`DELETE FROM execution_jobs WHERE project_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(ctx, query, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	const base = "/api/v1/automations"
	create := func(name, trigger, action string) map[string]any {
		data := map[string]any{"project_id": h.ProjectID, "name": name, "trigger": trigger, "action": action}
		if action == "generate_ai_draft" {
			data["action_config"] = `{"kind":"weekly_report"}`
		}
		return wikiObject(t, h, "POST", base+"/", data, 201)
	}
	rule := create("Notify", "approval_decided", "notify_owner")
	id := rule["id"].(string)
	path := base + "/" + id
	rule = wikiObject(t, h, "PUT", path, map[string]any{"description": "Owner reminder"}, 200)
	if rule["version"] != float64(2) {
		t.Fatal(rule)
	}
	listing := customFieldsRequest(h, h.Token, "GET", base+"/?project_id="+h.ProjectID, nil)
	if listing.Code != 200 || !strings.Contains(listing.Body.String(), id) {
		t.Fatal(listing.Code, listing.Body.String())
	}
	simulated := wikiObject(t, h, "POST", path+"/simulate", map[string]any{"event_payload": "ignored"}, 200)
	if simulated["status"] != "skipped" || simulated["event_payload"] != nil {
		t.Fatal(simulated)
	}
	wikiObject(t, h, "POST", path+"/runs/"+simulated["id"].(string)+"/cancel", nil, 409)
	bug := create("Bug", "approval_decided", "create_issue")
	tx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	runs, err := h.Server.store.TriggerAutomationsTx(ctx, tx, h.ProjectID, "approval_decided", "decision", &h.UserID)
	if err != nil || len(runs) != 2 {
		t.Fatal(runs, err)
	}
	for _, raw := range runs {
		var run map[string]any
		if err = json.Unmarshal(raw, &run); err != nil || run["status"] != "success" {
			t.Fatalf("%s: %v", raw, err)
		}
	}
	var sent string
	if err = tx.QueryRow(ctx, `SELECT status FROM notifications WHERE project_id=$1::uuid`, h.ProjectID).Scan(&sent); err != nil || sent != "sent" {
		t.Fatal(sent, err)
	}
	var count int
	if err = tx.QueryRow(ctx, `SELECT count(*) FROM work_item_key_aliases a JOIN work_items w ON w.id=a.work_item_id WHERE w.project_id=$1::uuid`, h.ProjectID).Scan(&count); err != nil || count != 1 {
		t.Fatal(count, err)
	}
	if err = tx.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	if got := h.count(t, "notifications", "project_id=$1", h.ProjectID); got != 0 {
		t.Fatal(got)
	}
	got := customFieldsRequest(h, h.Token, "GET", path+"/runs", nil)
	if got.Code != 200 || !strings.Contains(got.Body.String(), "模拟预览") || strings.Contains(got.Body.String(), "decision") {
		t.Fatal(got.Code, got.Body.String())
	}
	wikiObject(t, h, "DELETE", base+"/"+bug["id"].(string), nil, 204)
	wikiObject(t, h, "DELETE", path, nil, 204)
	aiRule := create("Weekly", "weekly_schedule", "generate_ai_draft")
	if aiRule["is_active"] != false {
		t.Fatal(aiRule)
	}
	id = aiRule["id"].(string)
	path = base + "/" + id
	wikiObject(t, h, "POST", path+"/simulate", map[string]any{}, 422)
	var job, run string
	if err = h.Pool.QueryRow(ctx, `INSERT INTO execution_jobs(id,project_id,action,idempotency_key,payload,lineage_status,status,cancel_requested,attempt_count) VALUES(gen_random_uuid(),$1::uuid,'scheduled_task','test-automation','{"kind":"ai_automation"}','system','failed',false,1) RETURNING id::text`, h.ProjectID).Scan(&job); err != nil {
		t.Fatal(err)
	}
	if err = h.Pool.QueryRow(ctx, `INSERT INTO automation_runs(id,rule_id,job_id,status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'failed') RETURNING id::text`, id, job).Scan(&run); err != nil {
		t.Fatal(err)
	}
	eventRule := wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "name": "Refine", "trigger": "work_item_updated", "action": "generate_ai_draft", "action_config": `{"kind":"requirement_refinement"}`}, 201)
	wikiObject(t, h, "PUT", base+"/"+eventRule["id"].(string), map[string]any{"is_active": true}, 200)
	eventTx, err := h.Pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer eventTx.Rollback(ctx)
	for i, want := range []int{1, 0} {
		if got, err := store.EnqueueWorkItemAutomationTx(ctx, eventTx, &h.ProjectID, h.ItemID, 1, "work_item_updated", "http"); err != nil || got != want {
			t.Fatalf("enqueue %d: got %d want %d: %v", i, got, want, err)
		}
	}
	if err = eventTx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	if got := h.count(t, "execution_jobs", "project_id=$1 AND payload->>'source_ref'=$2", h.ProjectID, "work_item:"+h.ItemID); got != 1 {
		t.Fatal(got)
	}
	runPath := path + "/runs/" + run
	if row := wikiObject(t, h, "POST", runPath+"/retry", nil, 200); row["status"] != "pending" {
		t.Fatal(row)
	}
	if row := wikiObject(t, h, "POST", runPath+"/cancel", nil, 200); row["status"] != "cancelled" {
		t.Fatal(row)
	}
}
