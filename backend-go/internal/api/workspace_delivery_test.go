package api

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func TestWorkspaceDeliveryPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	suffix := harnessSuffix(t)

	var outsiderID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role)
		VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"out-"+suffix, "out-"+suffix+"@example.test").Scan(&outsiderID); err != nil {
		t.Fatal(err)
	}
	outsiderToken, err := security.IssueToken("ai-draft-test-secret", outsiderID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}

	var project2, project3 string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"Visible "+suffix, "V"+strings.ToUpper(suffix[:6]), h.UserID).Scan(&project2); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id)
		VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"Hidden "+suffix, "H"+strings.ToUpper(suffix[:6]), outsiderID).Scan(&project3); err != nil {
		t.Fatal(err)
	}
	var project1Key string
	if err := h.Pool.QueryRow(ctx, `SELECT key FROM projects WHERE id=$1::uuid`, h.ProjectID).Scan(&project1Key); err != nil {
		t.Fatal(err)
	}

	t.Cleanup(func() {
		cleanup := context.Background()
		projects := []string{h.ProjectID, project2, project3}
		for _, statement := range []string{
			`DELETE FROM work_item_acceptance_evidence WHERE project_id = ANY($1::uuid[])`,
			`DELETE FROM risk_alerts WHERE project_id = ANY($1::uuid[])`,
			`DELETE FROM coding_agent_runs WHERE project_id = ANY($1::uuid[])`,
			`DELETE FROM work_items WHERE project_id = ANY($1::uuid[])`,
			`DELETE FROM project_members WHERE project_id = ANY($1::uuid[])`,
			`DELETE FROM projects WHERE id = ANY($1::uuid[])`,
		} {
			if _, err := h.Pool.Exec(cleanup, statement, projects); err != nil {
				t.Errorf("cleanup %q: %v", statement, err)
			}
		}
		if _, err := h.Pool.Exec(cleanup, `DELETE FROM users WHERE id=$1::uuid`, outsiderID); err != nil {
			t.Errorf("cleanup outsider: %v", err)
		}
	})

	seed := func(sql string, args ...any) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, sql, args...).Scan(&id); err != nil {
			t.Fatalf("seed: %v", err)
		}
		return id
	}
	now := time.Now().UTC().Truncate(time.Second)

	// Risks: 3 visible unclosed flow_intervention risks, plus excluded rows.
	r1 := seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','high','risk one','d','{}','active',$2,$2) RETURNING id::text`, h.ProjectID, now.Add(-2*time.Minute))
	r2 := seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','critical','risk two','d','{}','acknowledged',$2,$2) RETURNING id::text`, project2, now.Add(-1*time.Minute))
	r3 := seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention','medium','risk three','d','{}','active',$2,$2) RETURNING id::text`, project2, now)
	seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','high','resolved risk','d','{}','resolved',$2,$2) RETURNING id::text`, h.ProjectID, now)
	seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'schedule','high','other risk','d','{}','active',$2,$2) RETURNING id::text`, h.ProjectID, now)
	seed(`INSERT INTO risk_alerts(id,project_id,risk_type,severity,title,description,evidence,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,'flow_intervention_waiting','high','hidden risk','d','{}','active',$2,$2) RETURNING id::text`, project3, now)

	// Work items for evidence queue. Only owned needs_validation items in visible projects count.
	e1 := seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,number,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'evidence one','task','needs_validation','high',101,'[]'::json,$3,$3) RETURNING id::text`, h.ProjectID, h.UserID, now)
	e2 := seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,number,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'evidence two','task','needs_validation','medium',201,'[]'::json,$3,$3) RETURNING id::text`, project2, h.UserID, now.Add(-1*time.Minute))
	e3 := seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,number,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'evidence three','task','needs_validation','low',102,'[]'::json,$3,$3) RETURNING id::text`, h.ProjectID, h.UserID, now.Add(-2*time.Minute))
	seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'not mine','task','needs_validation','high','[]'::json,$4,$4) RETURNING id::text`, h.ProjectID, h.UserID, outsiderID, now)
	seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'done item','task','done','high','[]'::json,$3,$3) RETURNING id::text`, h.ProjectID, h.UserID, now)
	e6 := seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'hidden project item','task','needs_validation','high','[]'::json,$4,$4) RETURNING id::text`, project3, outsiderID, h.UserID, now)
	e7 := seed(`INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,number,clarification_questions,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'outsider item','task','needs_validation','high',301,'[]'::json,$3,$3) RETURNING id::text`, project3, outsiderID, now)

	seed(`INSERT INTO work_item_acceptance_evidence(id,project_id,work_item_id,kind,url,title,fingerprint,work_item_revision,created_by)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'pull_request','https://example.test/pr/1','PR 1','fp1',1,$3::uuid) RETURNING id::text`, h.ProjectID, e1, h.UserID)
	seed(`INSERT INTO work_item_acceptance_evidence(id,project_id,work_item_id,kind,sha,fingerprint,work_item_revision,created_by)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'commit','abc1234','fp2',1,$3::uuid) RETURNING id::text`, h.ProjectID, e1, h.UserID)
	seed(`INSERT INTO work_item_acceptance_evidence(id,project_id,work_item_id,kind,test_name,test_status,fingerprint,work_item_revision,created_by)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'test_result','t','passed','fp3',1,$3::uuid) RETURNING id::text`, h.ProjectID, e3, h.UserID)

	// Coding runs: active/failed only, no prompt leakage, visibility by project.
	run1 := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,work_item_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'agent-a','SECRET_PROMPT_ONE','/tmp/w','running',$4,$4) RETURNING id::text`, h.ProjectID, h.UserID, e1, now.Add(-2*time.Minute))
	run2 := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'agent-b','SECRET_PROMPT_TWO','/tmp/w','failed',$3,$3) RETURNING id::text`, project2, h.UserID, now.Add(-1*time.Minute))
	run3 := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,work_item_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'agent-c','SECRET_PROMPT_THREE','/tmp/w','pending',$4,$4) RETURNING id::text`, h.ProjectID, h.UserID, e3, now)
	seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'agent-d','done prompt','/tmp/w','completed',$3,$3) RETURNING id::text`, h.ProjectID, h.UserID, now)
	run5 := seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'agent-e','hidden run prompt','/tmp/w','running',$3,$3) RETURNING id::text`, project3, outsiderID, now)

	// A teammate's run and a run whose item moved out must not appear in my queue.
	seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1,$2,'teammate','private','/tmp/w','pending',$3,$3) RETURNING id::text`, h.ProjectID, outsiderID, now.Add(time.Minute))
	seed(`INSERT INTO coding_agent_runs(id,project_id,user_id,work_item_id,agent_name,prompt,workspace_path,status,created_at,updated_at)
		VALUES(gen_random_uuid(),$1,$2,$3,'moved','private','/tmp/w','failed',$4,$4) RETURNING id::text`, h.ProjectID, h.UserID, e6, now.Add(2*time.Minute))
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET created_at=$1 WHERE id=$2`, now.Add(time.Minute), e6); err != nil {
		t.Fatal(err)
	}
	get := func(token string) (map[string]any, string) {
		t.Helper()
		w := projectCRUDRequest(h, token, "GET", "/api/v1/workspace/summary?limit_per_category=2", nil)
		projectCRUDExpect(t, w, 200)
		var result map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
			t.Fatal(err)
		}
		return result, w.Body.String()
	}

	result, body := get(h.Token)
	if strings.Contains(body, e6) || strings.Contains(body, "hidden project item") {
		t.Error("hidden item leaked in summary")
	}
	if strings.Contains(body, "teammate") {
		t.Error("another user's coding run leaked")
	}
	if strings.Contains(body, "SECRET_PROMPT") {
		t.Fatal("workspace summary leaked coding run prompt")
	}
	categories := result["categories"].(map[string]any)
	if len(categories) != 6 {
		t.Fatalf("categories must stay exactly 6, got %d", len(categories))
	}
	delivery, ok := result["delivery"].(map[string]any)
	if !ok {
		t.Fatal("delivery object missing")
	}
	risks := delivery["risks"].(map[string]any)
	if risks["total"] != float64(3) || len(risks["items"].([]any)) != 2 {
		t.Fatalf("risks truncation/total wrong: %v", risks)
	}
	riskItems := risks["items"].([]any)
	if riskItems[0].(map[string]any)["id"] != r3 || riskItems[1].(map[string]any)["id"] != r2 {
		t.Fatalf("risks order wrong: %v", riskItems)
	}
	for _, raw := range riskItems {
		item := raw.(map[string]any)
		if item["id"] == r1 {
			t.Fatal("risks not truncated to 2")
		}
		if item["severity"] == nil || item["project_id"] == nil {
			t.Fatalf("risk missing fields: %v", item)
		}
	}

	runs := delivery["runs"].(map[string]any)
	if runs["total"] != float64(3) || len(runs["items"].([]any)) != 2 {
		t.Fatalf("runs truncation/total wrong: %v", runs)
	}
	runItems := runs["items"].([]any)
	if runItems[0].(map[string]any)["id"] != run3 || runItems[1].(map[string]any)["id"] != run2 {
		t.Fatalf("runs order wrong: %v", runItems)
	}
	if runItems[0].(map[string]any)["work_item_id"] != e3 {
		t.Fatalf("run work_item_id missing: %v", runItems[0])
	}
	if runItems[0].(map[string]any)["work_item_key"] == nil {
		t.Fatalf("run work_item_key missing: %v", runItems[0])
	}
	if _, leaked := runItems[0].(map[string]any)["prompt"]; leaked {
		t.Fatal("run item exposes prompt field")
	}

	evidence := delivery["evidence"].(map[string]any)
	if evidence["total"] != float64(3) || len(evidence["items"].([]any)) != 2 {
		t.Fatalf("evidence truncation/total wrong: %v", evidence)
	}
	evidenceItems := evidence["items"].([]any)
	if evidenceItems[0].(map[string]any)["id"] != e1 || evidenceItems[1].(map[string]any)["id"] != e2 {
		t.Fatalf("evidence order wrong: %v", evidenceItems)
	}
	if evidenceItems[0].(map[string]any)["evidence_count"] != float64(2) {
		t.Fatalf("evidence_count wrong: %v", evidenceItems[0])
	}
	if evidenceItems[1].(map[string]any)["evidence_count"] != float64(0) {
		t.Fatalf("zero evidence_count wrong: %v", evidenceItems[1])
	}
	if evidenceItems[0].(map[string]any)["work_item_key"] == nil {
		t.Fatalf("evidence work_item_key missing: %v", evidenceItems[0])
	}
	if evidenceItems[0].(map[string]any)["project_id"] == nil || evidenceItems[0].(map[string]any)["title"] == nil || evidenceItems[0].(map[string]any)["status"] != "needs_validation" {
		t.Fatalf("evidence missing fields: %v", evidenceItems[0])
	}

	// No duplicate ids in any delivery queue.
	for name, queue := range delivery {
		seen := map[string]bool{}
		for _, raw := range queue.(map[string]any)["items"].([]any) {
			id := raw.(map[string]any)["id"].(string)
			if seen[id] {
				t.Fatalf("%s contains duplicate id %s", name, id)
			}
			seen[id] = true
		}
	}

	// Non-member sees only their own project rows, never the hidden project.
	other, otherBody := get(outsiderToken)
	if strings.Contains(otherBody, "SECRET_PROMPT") || strings.Contains(otherBody, r1) || strings.Contains(otherBody, e1) || strings.Contains(otherBody, run1) {
		t.Fatal("non-member response leaked visible-project delivery rows")
	}
	otherDelivery := other["delivery"].(map[string]any)
	for _, name := range []string{"risks", "runs", "evidence"} {
		queue := otherDelivery[name].(map[string]any)
		if queue["total"] != float64(1) || len(queue["items"].([]any)) != 1 {
			t.Fatalf("outsider %s wrong: %v", name, queue)
		}
	}
	if otherDelivery["runs"].(map[string]any)["items"].([]any)[0].(map[string]any)["id"] != run5 {
		t.Fatalf("outsider run wrong: %v", otherDelivery["runs"])
	}
	if otherDelivery["evidence"].(map[string]any)["items"].([]any)[0].(map[string]any)["id"] != e7 {
		t.Fatalf("outsider evidence wrong: %v", otherDelivery["evidence"])
	}
}
