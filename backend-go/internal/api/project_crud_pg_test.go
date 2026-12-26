package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func projectCRUDHarness(t *testing.T) *aiHarness {
	t.Helper()
	if os.Getenv("RDTOOLS_TEST_DATABASE_URL") == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL for project CRUD PostgreSQL tests")
	}
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterProjectCRUDRoutes(mux)
	h.Server.RegisterAIStatusRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		// Every predicate is restricted to this harness's fresh random owner ID.
		// No schema, shared project, or unrelated public row is deleted.
		scope := ` IN(SELECT id FROM projects WHERE owner_id=$1::uuid)`
		for _, sql := range []string{
			`DELETE FROM ai_usage_records WHERE project_id` + scope, `DELETE FROM ai_decision_events WHERE project_id` + scope, `DELETE FROM ai_budget_reservations WHERE project_id` + scope,
			`DELETE FROM executor_capacities WHERE project_id` + scope,
			`DELETE FROM work_item_links WHERE source_id IN(SELECT id FROM work_items WHERE project_id` + scope + `) OR target_id IN(SELECT id FROM work_items WHERE project_id` + scope + `)`,
			`DELETE FROM sprint_items WHERE sprint_id IN(SELECT id FROM sprints WHERE project_id` + scope + `)`,
			`DELETE FROM sprints WHERE project_id` + scope, `DELETE FROM work_items WHERE project_id` + scope, `DELETE FROM milestones WHERE project_id` + scope,
			`DELETE FROM project_teams WHERE project_id` + scope,
			`DELETE FROM kanban_card_moves WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_swimlanes WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id` + scope + `)`,
			`DELETE FROM kanban_boards WHERE project_id` + scope, `DELETE FROM workflow_statuses WHERE project_id` + scope, `DELETE FROM role_permissions WHERE project_id` + scope,
			`DELETE FROM project_members WHERE project_id` + scope, `DELETE FROM projects WHERE owner_id=$1::uuid`,
		} {
			if _, err := h.Pool.Exec(context.Background(), sql, h.UserID); err != nil {
				t.Errorf("project fixture cleanup %s: %v", sql, err)
			}
		}
	})
	return h
}
func projectCRUDRequest(h *aiHarness, token, method, path string, body any) *httptest.ResponseRecorder {
	var raw []byte
	if body != nil {
		var err error
		raw, err = json.Marshal(body)
		if err != nil {
			panic(err)
		}
	}
	r := httptest.NewRequest(method, path, strings.NewReader(string(raw)))
	r.Header.Set("Authorization", "Bearer "+token)
	w := httptest.NewRecorder()
	h.Handler.ServeHTTP(w, r)
	return w
}
func projectCRUDExpect(t *testing.T, w *httptest.ResponseRecorder, status int) {
	t.Helper()
	if w.Code != status {
		t.Fatalf("status %d want %d: %s", w.Code, status, w.Body.String())
	}
}
func projectCRUDObjectResult(t *testing.T, w *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	var out map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}
func TestProjectCRUDPG(t *testing.T) {
	h := projectCRUDHarness(t)
	base := "/api/v1/projects/"
	project := base + h.ProjectID
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, h.Token, method, path, body)
	}
	projectCRUDExpect(t, do("GET", project, nil), 200)
	w := do("GET", base+"?status_=active", nil)
	projectCRUDExpect(t, w, 200)
	if !strings.Contains(w.Body.String(), h.ProjectID) {
		t.Fatal(w.Body.String())
	}
	projectCRUDExpect(t, do("GET", base+"?status_=invalid", nil), 422)
	projectCRUDExpect(t, do("GET", base+"?skip=-1", nil), 422)
	projectCRUDExpect(t, do("GET", base+"?limit=201", nil), 422)
	projectCRUDExpect(t, do("PUT", project, map[string]any{"key": "CHANGED"}), 409)
	projectCRUDExpect(t, do("PUT", project, map[string]any{"status": "completed"}), 200)
	projectCRUDExpect(t, do("PUT", project, map[string]any{"status": "archived"}), 400)
	projectCRUDExpect(t, do("PUT", project, map[string]any{"status": "active", "working_days": []int{4, 0}, "block_on_dependencies": true}), 200)
	key := "PCR" + strings.ToUpper(harnessSuffix(t))
	w = do("POST", base, map[string]any{"name": "New project", "key": key, "working_days": []int{6}, "block_on_dependencies": true})
	projectCRUDExpect(t, w, 201)
	created := projectCRUDObjectResult(t, w)
	id := created["id"].(string)
	if created["block_on_dependencies"] != false || len(created["working_days"].([]any)) != 5 {
		t.Fatalf("create service defaults: %v", created)
	}
	var statuses, columns int
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM workflow_statuses WHERE project_id=$1::uuid`, id).Scan(&statuses); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`, id).Scan(&columns); err != nil {
		t.Fatal(err)
	}
	if statuses != 7 || columns != 4 {
		t.Fatalf("creation side effects: statuses=%d columns=%d", statuses, columns)
	}
	projectCRUDExpect(t, do("POST", base, map[string]any{"name": "duplicate", "key": key}), 409)
	projectCRUDExpect(t, do("PUT", base+id, map[string]any{"key": key + "N"}), 200)
	// The Python model's default board is not a project delete cascade.
	projectCRUDExpect(t, do("DELETE", base+id, nil), 500)
	// A dependency-free seeded project can be deleted successfully.
	var empty string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),'empty',$1,'active',$2::uuid) RETURNING id::text`, "DEL"+strings.ToUpper(harnessSuffix(t)), h.UserID).Scan(&empty); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("DELETE", base+empty, nil), 204)
	projectCRUDExpect(t, do("GET", base+empty, nil), 404)
	w = do("POST", project+"/milestones", map[string]any{"name": "Release", "due_date": "2026-11-02T00:00:00"})
	projectCRUDExpect(t, w, 201)
	milestone := projectCRUDObjectResult(t, w)
	mid := milestone["id"].(string)
	projectCRUDExpect(t, do("GET", project+"/milestones", nil), 200)
	w = do("PUT", project+"/milestones/"+mid, map[string]any{"status": "completed"})
	projectCRUDExpect(t, w, 200)
	if projectCRUDObjectResult(t, w)["completed_at"] == nil {
		t.Fatal("missing completion timestamp")
	}
	projectCRUDExpect(t, do("PUT", base+id+"/milestones/"+mid, map[string]any{"name": "wrong project"}), 404)
	projectCRUDExpect(t, do("DELETE", project+"/milestones/"+mid, nil), 204)
	var team string
	if err := h.Pool.QueryRow(context.Background(), `INSERT INTO teams(id,name,key,status) VALUES(gen_random_uuid(),'project team',$1,'active') RETURNING id::text`, "PT"+strings.ToUpper(harnessSuffix(t))).Scan(&team); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM project_teams WHERE team_id=$1::uuid`, team); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM teams WHERE id=$1::uuid`, team); err != nil {
			t.Error(err)
		}
	})
	w = do("POST", project+"/teams", map[string]any{"team_id": team, "role": "viewer"})
	projectCRUDExpect(t, w, 201)
	if projectCRUDObjectResult(t, w)["team_name"] != "project team" {
		t.Fatal(w.Body.String())
	}
	projectCRUDExpect(t, do("POST", project+"/teams", map[string]any{"team_id": team}), 409)
	projectCRUDExpect(t, do("GET", project+"/teams", nil), 200)
	projectCRUDExpect(t, do("DELETE", project+"/teams/"+team, nil), 204)
	projectCRUDExpect(t, do("DELETE", project+"/teams/"+team, nil), 404)
	for _, suffix := range []string{"overview", "repositories", "coding-agent-runs", "approvals"} {
		projectCRUDExpect(t, do("GET", project+"/"+suffix, nil), 200)
	}
}
func TestProjectCRUDPlanningReportsPG(t *testing.T) {
	h := projectCRUDHarness(t)
	ctx := context.Background()
	project := "/api/v1/projects/" + h.ProjectID
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET owner_id=$2::uuid,status='in_progress',number=1,start_date='2026-09-28',due_date='2026-09-30',remaining_estimate=12,story_points=5 WHERE id=$1::uuid`, h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO executor_capacities(id,project_id,user_id,capacity_kind,available_hours_per_day,capacity_share,max_review_slots,unavailable_dates,revision) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'human',8,0.5,2,'["2026-09-29"]',1)`, h.ProjectID, h.UserID); err != nil {
		t.Fatal(err)
	}
	var done, sprint string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,title,type,status,priority,project_id,reporter_id,number,clarification_questions) VALUES(gen_random_uuid(),'done','task','done','medium',$1::uuid,$2::uuid,2,'[]') RETURNING id::text`, h.ProjectID, h.UserID).Scan(&done); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'blocked_by')`, done, h.ItemID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO sprints(id,project_id,name,status) VALUES(gen_random_uuid(),$1::uuid,'active','active') RETURNING id::text`, h.ProjectID).Scan(&sprint); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO sprint_items(id,sprint_id,work_item_id,assignee_id,reviewer_id) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$4::uuid,$4::uuid),(gen_random_uuid(),$1::uuid,$3::uuid,NULL,NULL)`, sprint, h.ItemID, done, h.UserID); err != nil {
		t.Fatal(err)
	}
	w := projectCRUDRequest(h, h.Token, "GET", project+"/workload?date_from=2026-09-28&date_to=2026-09-29&as_of=2026-09-27", nil)
	projectCRUDExpect(t, w, 200)
	load := projectCRUDObjectResult(t, w)
	members := load["members"].([]any)
	if len(members) != 1 {
		t.Fatal(load)
	}
	member := members[0].(map[string]any)
	if member["planned_hours"] != float64(6) || member["capacity_hours"] != float64(4) || member["overloaded"] != true || member["story_points"] != float64(5) || member["review_slots_used"] != float64(1) {
		t.Fatalf("workload=%v", member)
	}
	w = projectCRUDRequest(h, h.Token, "GET", project+"/timeline", nil)
	projectCRUDExpect(t, w, 200)
	timeline := projectCRUDObjectResult(t, w)
	if len(timeline["items"].([]any)) != 2 || timeline["undated_item_count"] != float64(1) {
		t.Fatal(timeline)
	}
	links := timeline["dependencies"].([]any)
	if len(links) != 1 || links[0].(map[string]any)["source_id"] != h.ItemID {
		t.Fatal(timeline)
	}
	w = projectCRUDRequest(h, h.Token, "GET", project+"/overview", nil)
	projectCRUDExpect(t, w, 200)
	overview := projectCRUDObjectResult(t, w)
	active := overview["active_sprints"].([]any)
	if len(active) != 1 || active[0].(map[string]any)["total_items"] != float64(2) || active[0].(map[string]any)["done_items"] != float64(1) {
		t.Fatal(overview)
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", project+"/workload?date_from=2026-02-01&date_to=2026-01-01", nil), 422)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", project+"/workload?date_from=2026-01-01&date_to=2027-01-03", nil), 422)
}
func TestProjectCRUDAISettingsPG(t *testing.T) {
	h := projectCRUDHarness(t)
	ctx := context.Background()
	target := "/api/v1/projects/" + h.ProjectID + "/ai-settings"
	w := projectCRUDRequest(h, h.Token, "GET", target, nil)
	projectCRUDExpect(t, w, 200)
	if len(projectCRUDObjectResult(t, w)["features"].([]any)) != 11 {
		t.Fatal(w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_usage_records(id,call_id,project_id,task_type,feature_id,provider,model,total_tokens,latency_ms,cost_usd,pricing_version,measurement_status) VALUES(gen_random_uuid(),$2,$1::uuid,'intake','requirement.create','test','test',80,100,0.1,'test','measured'),(gen_random_uuid(),$3,$1::uuid,'intake','requirement.create','test','test',10,400,0.2,'test','measured')`, h.ProjectID, "pcrud-"+harnessSuffix(t), "pcrud-"+harnessSuffix(t)); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO ai_decision_events(id,project_id,subject_type,subject_id,generation_batch_id,task_type,prompt_version,decision) VALUES(gen_random_uuid(),$1::uuid,'ai_draft',gen_random_uuid(),gen_random_uuid(),'intake','v1','accepted')`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	w = projectCRUDRequest(h, h.Token, "PUT", target, map[string]any{"enabled_features": map[string]bool{"assistant": false}, "monthly_token_budget": 100})
	projectCRUDExpect(t, w, 200)
	result := projectCRUDObjectResult(t, w)
	budget := result["budget"].(map[string]any)
	if budget["used_tokens"] != float64(90) || budget["warning_level"] != "warning" || budget["usage_percent"] != float64(90) {
		t.Fatal(budget)
	}
	usage := result["usage"].([]any)
	if len(usage) != 1 {
		t.Fatal(usage)
	}
	row := usage[0].(map[string]any)
	if row["adoption_rate"] != float64(1) || row["latency_p50_ms"] != float64(100) || row["latency_p95_ms"] != float64(400) {
		t.Fatal(row)
	}
	w = projectCRUDRequest(h, h.Token, "PUT", target, map[string]any{"monthly_budget_usd": "1.5"})
	projectCRUDExpect(t, w, 200)
	if projectCRUDObjectResult(t, w)["budget"].(map[string]any)["monthly_budget_usd"] != "1.5" {
		t.Fatal(w.Body.String())
	}
	w = projectCRUDRequest(h, h.Token, "PUT", target, map[string]any{"enabled_features": map[string]bool{"unknown": false}})
	projectCRUDExpect(t, w, 422)
	if !strings.Contains(w.Body.String(), "ai_feature_not_registered") {
		t.Fatal(w.Body.String())
	}
	// An unknown cost remains unknown instead of being counted as free.
	if _, err := h.Pool.Exec(ctx, `UPDATE ai_usage_records SET cost_usd=NULL WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	w = projectCRUDRequest(h, h.Token, "GET", target, nil)
	projectCRUDExpect(t, w, 200)
	budget = projectCRUDObjectResult(t, w)["budget"].(map[string]any)
	if budget["cost_unknown"] != true || budget["used_cost_usd"] != nil {
		t.Fatal(budget)
	}
}
func TestProjectCRUDPermissionsPG(t *testing.T) {
	h := projectCRUDHarness(t)
	ctx := context.Background()
	project := "/api/v1/projects/" + h.ProjectID
	var actor string
	suffix := harnessSuffix(t)
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),$1,$2,true,'member') RETURNING id::text`, "proj-"+suffix, suffix+"@example.test").Scan(&actor); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM project_members WHERE user_id=$1::uuid`, actor); err != nil {
			t.Error(err)
		}
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM users WHERE id=$1::uuid`, actor); err != nil {
			t.Error(err)
		}
	})
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, actor, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, token, method, path, body)
	}
	projectCRUDExpect(t, do("GET", project, nil), 403)
	w := do("GET", "/api/v1/projects/", nil)
	projectCRUDExpect(t, w, 200)
	if strings.Contains(w.Body.String(), h.ProjectID) {
		t.Fatal("private project listed")
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'viewer')`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("GET", project, nil), 200)
	projectCRUDExpect(t, do("GET", project+"/timeline", nil), 200)
	projectCRUDExpect(t, do("PUT", project, map[string]any{"name": "denied"}), 403)
	projectCRUDExpect(t, do("DELETE", project, nil), 403)
	projectCRUDExpect(t, do("POST", project+"/milestones", map[string]any{"name": "denied"}), 403)
	projectCRUDExpect(t, do("GET", project+"/ai-settings", nil), 403)
	if _, err := h.Pool.Exec(ctx, `UPDATE project_members SET role='member' WHERE project_id=$1::uuid AND user_id=$2::uuid`, h.ProjectID, actor); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("POST", project+"/milestones", map[string]any{"name": "allowed"}), 201)
	projectCRUDExpect(t, do("POST", project+"/teams", map[string]any{"team_id": "01234567-89ab-cdef-0123-456789abcdef"}), 403)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed) VALUES(gen_random_uuid(),$1::uuid,'member','work_items','view',false)`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("GET", project+"/timeline", nil), 403)
	projectCRUDExpect(t, do("GET", project+"/workload", nil), 403)
	projectCRUDExpect(t, do("GET", project+"/overview", nil), 200)
}

func TestProjectCRUDOrgIsolationPG(t *testing.T) {
	h := projectCRUDHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	var orgA, orgB, userA, projectA, projectB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,$2,'strict') RETURNING id::text`, "oa-"+suffix, "组织A").Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,$2,'strict') RETURNING id::text`, "ob-"+suffix, "组织B").Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,'member',$3::uuid) RETURNING id::text`, "orgu-"+suffix, "orgu-"+suffix+"@example.test", orgA).Scan(&userA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),'A项目',$1,'active',$2::uuid,$3::uuid) RETURNING id::text`, "OA"+strings.ToUpper(suffix[:5]), userA, orgA).Scan(&projectA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),'B项目',$1,'active',$2::uuid,$3::uuid) RETURNING id::text`, "OB"+strings.ToUpper(suffix[:5]), h.UserID, orgB).Scan(&projectB); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM projects WHERE id IN ($1::uuid, $2::uuid)`, projectA, projectB); err != nil {
			t.Errorf("cleanup org projects: %v", err)
		}
		if _, err := h.Pool.Exec(ctx, `DELETE FROM users WHERE id=$1::uuid`, userA); err != nil {
			t.Errorf("cleanup org user: %v", err)
		}
		if _, err := h.Pool.Exec(ctx, `DELETE FROM organizations WHERE id IN ($1::uuid, $2::uuid)`, orgA, orgB); err != nil {
			t.Errorf("cleanup orgs: %v", err)
		}
	})
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, userA, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	do := func(method, path string) *httptest.ResponseRecorder {
		return projectCRUDRequest(h, token, method, path, nil)
	}
	w := do("GET", "/api/v1/projects/")
	projectCRUDExpect(t, w, 200)
	body := w.Body.String()
	if !strings.Contains(body, projectA) || strings.Contains(body, projectB) {
		t.Fatalf("strict org list leaked: %s", body)
	}
	projectCRUDExpect(t, do("GET", "/api/v1/projects/"+projectA), 200)
	projectCRUDExpect(t, do("GET", "/api/v1/projects/"+projectB), 404)
	// Relaxing the caller's own organization does not open the other tenant:
	// organization B is still strict, so its project stays hidden (404) while
	// the caller keeps reading its own organization's project.
	if _, err := h.Pool.Exec(ctx, `UPDATE organizations SET isolation_mode='portfolio_logical' WHERE id=$1::uuid`, orgA); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("GET", "/api/v1/projects/"+projectB), 404)
	projectCRUDExpect(t, do("GET", "/api/v1/projects/"+projectA), 200)
	// Only when no organization is strict any more does the cross-organization
	// project become a plain permission error instead of a hidden 404.
	if _, err := h.Pool.Exec(ctx, `UPDATE organizations SET isolation_mode='portfolio_logical' WHERE id=$1::uuid`, orgB); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, do("GET", "/api/v1/projects/"+projectB), 403)
}
