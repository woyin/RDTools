package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestTraceabilityMatrixPG(t *testing.T) {
	h := wikiHarness(t)
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET requirement_kind='user' WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	var caseID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO test_cases (id,project_id,work_item_id,title,priority,status,type,ai_generated) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'linked case','medium','active','functional',false) RETURNING id::text`, h.ProjectID, h.ItemID).Scan(&caseID); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(ctx, `DELETE FROM test_cases WHERE id=$1::uuid`, caseID); err != nil {
			t.Error(err)
		}
	})
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var request struct{ Messages []struct{ Content string } }
		if err := json.NewDecoder(r.Body).Decode(&request); err != nil || len(request.Messages) == 0 || !strings.Contains(request.Messages[0].Content, h.ItemID) {
			t.Error("missing requirement matrix")
		}
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"message": map[string]any{"content": "覆盖分析"}, "finish_reason": "stop"}}})
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("trace-test", "test-model", upstream.URL)
	mux := http.NewServeMux()
	h.Server.RegisterTraceabilityRoutes(mux)
	h.Handler = mux
	base := "/api/v1/traceability/projects/" + h.ProjectID
	result := wikiObject(t, h, "GET", base+"/requirements", nil, 200)
	rows := result["requirements"].([]any)
	if len(rows) != 1 {
		t.Fatal(result)
	}
	row := rows[0].(map[string]any)
	if row["requirement_id"] != h.ItemID || row["test_case_count"] != float64(1) || row["coverage_status"] != "covered" {
		t.Fatal(row)
	}
	result = wikiObject(t, h, "POST", base+"/ai-gap-analysis", nil, 200)
	if result["analysis"] != "覆盖分析" {
		t.Fatal(result)
	}
}
