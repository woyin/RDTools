package api

import (
	"context"
	"net/http"
	"testing"
)

func TestMetricsEvidencePG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterMetricsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM integration_events WHERE integration_id IN(SELECT id FROM integrations WHERE project_id=$1::uuid)`, `DELETE FROM integrations WHERE project_id=$1::uuid`, `DELETE FROM notifications WHERE project_id=$1::uuid`, `DELETE FROM audit_logs WHERE entity_id IN(SELECT id::text FROM work_items WHERE project_id=$1::uuid)`} {
			if _, err := h.Pool.Exec(context.Background(), sql, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	var git, ci, sprint, team string
	for _, v := range []struct {
		kind string
		dest *string
	}{{"github", &git}, {"jenkins", &ci}} {
		if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,enabled,webhook_token) VALUES(gen_random_uuid(),$1::uuid,$2,$2,true,gen_random_uuid()::text) RETURNING id::text`, h.ProjectID, v.kind).Scan(v.dest); err != nil {
			t.Fatal(err)
		}
	}
	events := []struct{ integration, kind, external, payload, stamp string }{{git, "pull_request", "pr1", `{"action":"opened"}`, "2026-11-16 10:00:00"}, {git, "pull_request_merge", "pr1", `{}`, "2026-11-16 12:00:00"}, {git, "push", "push1", `{"commits":[{"author":{"name":"alice"}},{"author":"bob"}]}`, "2026-11-16 13:00:00"}, {ci, "build_started", "b1", `{}`, "2026-11-16 10:00:00"}, {ci, "build_completed", "b1", `{"status":"success"}`, "2026-11-16 10:10:00"}}
	for _, e := range events {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO integration_events(id,integration_id,event_type,external_id,payload,processed,created_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,false,$5::timestamp)`, e.integration, e.kind, e.external, e.payload, e.stamp); err != nil {
			t.Fatal(err)
		}
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO sprints(id,project_id,name,status,start_date,end_date) VALUES(gen_random_uuid(),$1::uuid,'metric sprint','active','2026-11-15','2026-11-30') RETURNING id::text`, h.ProjectID).Scan(&sprint); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET status='done',original_estimate=8 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO sprint_items(id,sprint_id,work_item_id) VALUES(gen_random_uuid(),$1::uuid,$2::uuid)`, sprint, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO teams(id,name,key,status) VALUES(gen_random_uuid(),'metrics team',$1,'active') RETURNING id::text`, "M"+harnessSuffix(t)).Scan(&team); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM team_members WHERE team_id=$1::uuid`, team)
		_, _ = h.Pool.Exec(context.Background(), `DELETE FROM teams WHERE id=$1::uuid`, team)
	})
	if _, err := h.Pool.Exec(ctx, `INSERT INTO team_members(id,team_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, team, h.UserID); err != nil {
		t.Fatal(err)
	}
	do := func(method, path string) map[string]any {
		w := projectCRUDRequest(h, h.Token, method, path, nil)
		projectCRUDExpect(t, w, 200)
		return projectCRUDObjectResult(t, w)
	}
	base := "/api/v1/metrics/projects/" + h.ProjectID + "/"
	g := do("GET", base+"git-metrics?days=365")
	if g["commits"].(map[string]any)["total_commits"] != float64(2) || g["code_review"].(map[string]any)["avg_review_hours"] != float64(2) {
		t.Fatal(g)
	}
	c := do("GET", base+"cicd-metrics?days=365")
	if c["builds"].(map[string]any)["avg_duration_minutes"] != float64(10) {
		t.Fatal(c)
	}
	v := do("GET", "/api/v1/metrics/sprints/"+sprint+"/velocity")
	if v["completed_points"] != float64(8) {
		t.Fatal(v)
	}
	do("GET", "/api/v1/metrics/sprints/"+sprint+"/burndown")
	prediction := do("GET", "/api/v1/metrics/sprints/"+sprint+"/prediction")
	if prediction["completion_probability"] != float64(1) {
		t.Fatal(prediction)
	}
	do("GET", "/api/v1/metrics/teams/"+team+"/health")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_items(id,title,type,status,priority,project_id,reporter_id,clarification_questions,updated_at) SELECT gen_random_uuid(),'stuck','task','in_progress','medium',$1::uuid,$2::uuid,'[]',now()-interval '10 days' FROM generate_series(1,6)`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	a := do("POST", base+"check-alerts")
	if a["alerts_triggered"].(float64) < 1 {
		t.Fatal(a)
	}
	var notifications int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM notifications WHERE project_id=$1::uuid`, h.ProjectID).Scan(&notifications); err != nil {
		t.Fatal(err)
	}
	if notifications < 1 {
		t.Fatal("alert failed to persist notification")
	}
}
