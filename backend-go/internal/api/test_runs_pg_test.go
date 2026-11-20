package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

func TestTestRunsLifecyclePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM work_item_links`); err != nil {
			t.Error(err)
		}
	})
	mux := http.NewServeMux()
	h.Server.RegisterTestRunRoutes(mux)
	h.Handler = mux
	request := func(method, path string, body any, status int) map[string]any {
		w := customFieldsRequest(h, h.Token, method, path, body)
		customFieldsStatus(t, w, status)
		out := map[string]any{}
		if status != 204 {
			if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
				t.Fatal(err)
			}
		}
		return out
	}
	run := request("POST", "/api/v1/test-runs/", map[string]any{"project_id": h.ProjectID, "name": "回归", "work_item_id": h.ItemID, "results": []any{map[string]any{"work_item_id": h.ItemID, "status": "passed"}}}, 201)
	id := run["id"].(string)
	if len(run["results"].([]any)) != 1 {
		t.Fatal(run)
	}
	// Force the result insert to fail after the defect and its link are created.
	if _, err := h.Pool.Exec(context.Background(), "ALTER TABLE test_run_results ADD CHECK (actual_result <> 'force rollback')"); err != nil {
		t.Fatal(err)
	}
	failed := customFieldsRequest(h, h.Token, "POST", "/api/v1/test-runs/"+id+"/results", map[string]any{"status": "failed", "actual_result": "force rollback", "create_bug_on_failure": true})
	if failed.Code < 400 {
		t.Fatalf("expected rejected result, got %d: %s", failed.Code, failed.Body.String())
	}
	var defects int
	if err := h.Pool.QueryRow(context.Background(), "SELECT count(*) FROM work_items WHERE source_summary=$1", "test_run:"+id+":case:general").Scan(&defects); err != nil || defects != 0 {
		t.Fatalf("failed insert left %d defects: %v", defects, err)
	}
	first := request("POST", "/api/v1/test-runs/"+id+"/results", map[string]any{"status": "failed", "actual_result": "接口500", "create_bug_on_failure": true}, 201)
	second := request("POST", "/api/v1/test-runs/"+id+"/results", map[string]any{"status": "failed", "actual_result": "仍为500", "create_bug_on_failure": true}, 201)
	if first["bug_work_item_id"] == nil || first["bug_work_item_id"] != second["bug_work_item_id"] {
		t.Fatal(first, second)
	}
	origin := request("GET", "/api/v1/test-runs/by-defect/"+first["bug_work_item_id"].(string), nil, 200)
	if origin["run_id"] != id || origin["name"] != "回归" || len(origin) != 2 {
		t.Fatal(origin)
	}
	request("PUT", "/api/v1/test-runs/"+id+"/results/"+first["id"].(string), map[string]any{"status": "passed"}, 200)
	request("GET", "/api/v1/test-runs/"+id, nil, 200)
	request("POST", "/api/v1/test-runs/"+id+"/summary/adopt", map[string]any{"summary": "人工总结"}, 200)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/test-runs/"+id+"/summary", map[string]any{}), 503)
	request("DELETE", "/api/v1/test-runs/"+id, nil, 204)
}
