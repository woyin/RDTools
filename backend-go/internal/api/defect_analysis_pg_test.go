package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestDefectRootCausePG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": "真实上游协议测试的根因分析"}}}, "usage": map[string]any{"total_tokens": 10}})
	}))
	defer upstream.Close()
	h := newAIHarness(t, openAISettings("test-key", "gpt-test", upstream.URL))
	mux := http.NewServeMux()
	h.Server.RegisterDefectAnalysisRoutes(mux)
	h.Handler = mux
	result := projectCRUDRequest(h, h.Token, "POST", "/api/v1/defect-analysis/root-cause-drafts", map[string]any{"work_item_id": h.ItemID, "logs": "timeout", "steps_to_reproduce": "click"})
	projectCRUDExpect(t, result, 200)
	draft := projectCRUDObjectResult(t, result)
	id := draft["draft_id"].(string)
	if draft["root_cause"] != "真实上游协议测试的根因分析" {
		t.Fatal(draft)
	}
	body := map[string]any{"draft_id": id, "root_cause": "审阅后的根因", "remediation_plan": "补充回归", "expected_revision": 9}
	path := "/api/v1/defect-analysis/root-cause-drafts/" + id + "/adopt"
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", path, body), 409)
	body["expected_revision"] = 1
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", path, body), 200)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", path, body), 409)
	var description string
	var revision, receipts int
	if err := h.Pool.QueryRow(context.Background(), `SELECT description,revision FROM work_items WHERE id=$1::uuid`, h.ItemID).Scan(&description, &revision); err != nil {
		t.Fatal(err)
	}
	if revision != 2 || !strings.Contains(description, "审阅后的根因") {
		t.Fatalf("revision=%d description=%s", revision, description)
	}
	if err := h.Pool.QueryRow(context.Background(), `SELECT count(*) FROM ai_draft_adoptions WHERE draft_id=$1::uuid`, id).Scan(&receipts); err != nil {
		t.Fatal(err)
	}
	if receipts != 1 {
		t.Fatal(receipts)
	}
}
