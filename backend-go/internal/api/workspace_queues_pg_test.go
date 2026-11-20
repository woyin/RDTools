package api

import (
	"context"
	"net/http"
	"testing"
)

func TestWorkspaceAllQueuesPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterWorkspaceRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	t.Cleanup(func() {
		for _, sql := range []string{`DELETE FROM test_case_drafts WHERE project_id=$1::uuid`, `DELETE FROM approval_requests WHERE project_id=$1::uuid`, `DELETE FROM agent_runs WHERE project_id=$1::uuid`} {
			if _, err := h.Pool.Exec(context.Background(), sql, h.ProjectID); err != nil {
				t.Error(err)
			}
		}
	})
	for _, sql := range []string{`INSERT INTO test_case_drafts(id,project_id,suggested_by,test_type,payload) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'functional','{}')`, `INSERT INTO approval_requests(id,project_id,requester_id,title,entity_type,status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'approve','work_item','pending')`, `INSERT INTO agent_runs(id,project_id,user_id,goal,status,error_code) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'retry','failed','timeout')`, `INSERT INTO work_items(id,project_id,reporter_id,owner_id,title,type,status,priority,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$2::uuid,'validate','task','needs_validation','high','[]')`} {
		if _, err := h.Pool.Exec(ctx, sql, h.ProjectID, h.UserID); err != nil {
			t.Fatal(err)
		}
	}
	w := projectCRUDRequest(h, h.Token, "GET", "/api/v1/workspace/summary?limit_per_category=1", nil)
	projectCRUDExpect(t, w, 200)
	result := projectCRUDObjectResult(t, w)
	categories := result["categories"].(map[string]any)
	for _, key := range []string{"to_triage", "to_validate", "owned", "to_adopt", "to_approve", "failed_runs"} {
		v := categories[key].(map[string]any)
		if v["total"] != float64(1) || len(v["items"].([]any)) != 1 {
			t.Fatalf("%s=%v", key, v)
		}
	}
}
