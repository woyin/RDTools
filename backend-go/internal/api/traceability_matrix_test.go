package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"
)

func TestTraceabilityMatrixExpandedPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	mux := http.NewServeMux()
	h.Server.RegisterTraceabilityRoutes(mux)
	h.Handler = mux
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET requirement_kind='user',acceptance_criteria=$2 WHERE id=$1::uuid`, h.ItemID, "criterion one\ncriterion two\n\n"); err != nil {
		t.Fatal(err)
	}
	var caseID, bugID, integration, otherProject, otherItem, otherCase, otherBug string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_cases(id,project_id,work_item_id,title,priority,status,type,ai_generated) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'linked case','medium','active','functional',false) RETURNING id::text`, h.ProjectID, h.ItemID).Scan(&caseID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,title,reporter_id,type,status,priority,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,9901,'matrix bug',$2::uuid,'bug','open','high','[]'::json) RETURNING id::text`, h.ProjectID, h.UserID).Scan(&bugID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_item_links(id,source_id,target_id,link_type) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'relates_to')`, bugID, h.ItemID); err != nil {
		t.Fatal(err)
	}
	var runID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_runs(id,project_id,work_item_id,name,status,summary,started_at,completed_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'matrix run','completed','ok',now(),now()) RETURNING id::text`, h.ProjectID, h.ItemID).Scan(&runID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO test_run_results(id,run_id,test_case_id,work_item_id,status,actual_result,bug_work_item_id,executed_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'failed','boom',$4::uuid,now())`, runID, caseID, h.ItemID, bugID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token) VALUES(gen_random_uuid(),$1::uuid,'github','matrix github',$2,true,gen_random_uuid()::text) RETURNING id::text`, h.ProjectID, `{"repo_url":"https://github.com/acme/matrix"}`).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	for _, link := range []struct{ kind, external string }{{"commit", "abcdef1234567890abcdef1234567890abcdef12"}, {"pull_request", "42"}} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO git_work_item_links(id,integration_id,project_id,work_item_id,link_type,external_id,title,url,branch,metadata) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,$4,$5,$4,'https://example.test/link','feature/matrix','{}'::json)`, integration, h.ProjectID, h.ItemID, link.kind, link.external); err != nil {
			t.Fatal(err)
		}
	}
	// A second project's nodes must never appear in this project's matrix.
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),'Matrix Other',$1,'active',$2::uuid) RETURNING id::text`, "MX"+harnessSuffix(t)[:4], h.UserID).Scan(&otherProject); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,title,reporter_id,type,status,priority,requirement_kind,acceptance_criteria,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,1,'other requirement',$2::uuid,'feature','needs_triage','high','user','other criterion','[]'::json) RETURNING id::text`, otherProject, h.UserID).Scan(&otherItem); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_cases(id,project_id,work_item_id,title,priority,status,type,ai_generated) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'other case','medium','active','functional',false) RETURNING id::text`, otherProject, otherItem).Scan(&otherCase); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,title,reporter_id,type,status,priority,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,2,'other bug',$2::uuid,'bug','open','low','[]'::json) RETURNING id::text`, otherProject, h.UserID).Scan(&otherBug); err != nil {
		t.Fatal(err)
	}
	var otherIntegration string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,config,enabled,webhook_token) VALUES(gen_random_uuid(),$1::uuid,'github','other github',$2,true,gen_random_uuid()::text) RETURNING id::text`, otherProject, `{"repo_url":"https://github.com/acme/other"}`).Scan(&otherIntegration); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO git_work_item_links(id,integration_id,project_id,work_item_id,link_type,external_id,title,metadata) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3::uuid,'commit','othersha','other commit','{}'::json)`, otherIntegration, otherProject, otherItem); err != nil {
		t.Fatal(err)
	}

	t.Cleanup(func() {
		cleanup := context.Background()
		for _, statement := range []struct {
			sql  string
			args []any
		}{
			{`UPDATE users SET organization_id=NULL WHERE id=$1::uuid`, []any{h.UserID}},
			{`UPDATE projects SET organization_id=NULL WHERE id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM work_item_links WHERE source_id=$1::uuid OR target_id=$2::uuid`, []any{bugID, h.ItemID}},
			{`DELETE FROM test_run_results WHERE run_id=$1::uuid`, []any{runID}},
			{`DELETE FROM test_runs WHERE id=$1::uuid`, []any{runID}},
			{`DELETE FROM test_cases WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM integrations WHERE project_id=$1::uuid`, []any{h.ProjectID}},
			{`DELETE FROM work_item_links WHERE source_id=$1::uuid OR target_id=$2::uuid`, []any{otherBug, otherItem}},
			{`DELETE FROM test_cases WHERE project_id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM git_work_item_links WHERE project_id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM integrations WHERE project_id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM work_items WHERE project_id=$1::uuid`, []any{otherProject}},
			{`DELETE FROM projects WHERE id=$1::uuid`, []any{otherProject}},
		} {
			if _, err := h.Pool.Exec(cleanup, statement.sql, statement.args...); err != nil {
				t.Errorf("cleanup %q: %v", statement.sql, err)
			}
		}
	})
	result := wikiObject(t, h, "GET", "/api/v1/traceability/projects/"+h.ProjectID+"/matrix", nil, 200)
	raw, _ := json.Marshal(result)
	for _, leaked := range []string{otherProject, otherItem, otherCase, otherBug, "othersha", "other criterion"} {
		if strings.Contains(string(raw), leaked) {
			t.Fatalf("cross-project node %q leaked into matrix: %s", leaked, raw)
		}
	}
	criteria := result["acceptance_criteria"].([]any)
	if len(criteria) != 2 || criteria[0].(map[string]any)["text"] != "criterion one" || criteria[1].(map[string]any)["id"] != h.ItemID+":1" {
		t.Fatalf("criteria: %v", criteria)
	}
	changes := result["changes"].([]any)
	if len(changes) != 2 {
		t.Fatalf("changes: %v", changes)
	}
	cases := result["test_cases"].([]any)
	if len(cases) != 1 {
		t.Fatalf("test cases: %v", cases)
	}
	testCase := cases[0].(map[string]any)
	if testCase["id"] != caseID || testCase["result_count"] != float64(1) || testCase["failed_or_blocked_results"] != float64(1) || testCase["requirement_id"] != h.ItemID {
		t.Fatalf("test case node: %v", testCase)
	}
	bugs := testCase["bug_ids"].([]any)
	if len(bugs) != 1 || bugs[0] != bugID {
		t.Fatalf("test case bugs: %v", bugs)
	}
	defects := result["defects"].([]any)
	if len(defects) != 1 {
		t.Fatalf("defects: %v", defects)
	}
	defect := defects[0].(map[string]any)
	if defect["id"] != bugID || defect["requirement_id"] != h.ItemID || !strings.Contains(defect["source"].(string), "work_item_link") || !strings.Contains(defect["source"].(string), "test_run_result") {
		t.Fatalf("defect node: %v", defect)
	}
	links := result["links"].([]any)
	hasLink := func(fromKind, fromID, toKind, toID string) bool {
		for _, entry := range links {
			link := entry.(map[string]any)
			if link["from_kind"] == fromKind && link["from_id"] == fromID && link["to_kind"] == toKind && link["to_id"] == toID {
				return true
			}
		}
		return false
	}
	if !hasLink("requirement", h.ItemID, "acceptance_criterion", h.ItemID+":0") ||
		!hasLink("requirement", h.ItemID, "test_case", caseID) ||
		!hasLink("requirement", h.ItemID, "defect", bugID) ||
		!hasLink("test_case", caseID, "defect", bugID) ||
		!hasLink("requirement", h.ItemID, "change", changes[0].(map[string]any)["id"].(string)) {
		t.Fatalf("missing bidirectional links: %v", links)
	}
	requirements := result["requirements"].([]any)
	if len(requirements) != 1 || requirements[0].(map[string]any)["requirement_id"] != h.ItemID {
		t.Fatalf("requirements key must be preserved: %v", requirements)
	}

	// Strict organization isolation: a project owned by another organization is hidden (404).
	var orgA, orgB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,'Org A','strict') RETURNING id::text`, "orga-"+harnessSuffix(t)).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,'Org B','strict') RETURNING id::text`, "orgb-"+harnessSuffix(t)).Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid`, h.UserID, orgA); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET organization_id=$2::uuid WHERE id=$1::uuid`, h.ProjectID, orgB); err != nil {
		t.Fatal(err)
	}
	denied := customFieldsRequest(h, h.Token, "GET", "/api/v1/traceability/projects/"+h.ProjectID+"/matrix", nil)
	if denied.Code != http.StatusNotFound {
		t.Fatalf("strict organization isolation must hide the project: %d %s", denied.Code, denied.Body.String())
	}
	deniedRequirements := customFieldsRequest(h, h.Token, "GET", "/api/v1/traceability/projects/"+h.ProjectID+"/requirements", nil)
	if deniedRequirements.Code != http.StatusNotFound {
		t.Fatalf("strict organization isolation must hide requirement traceability: %d %s", deniedRequirements.Code, deniedRequirements.Body.String())
	}
}
