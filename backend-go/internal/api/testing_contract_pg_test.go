package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

func TestTestingDraftCoverageAndGatesPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	ctx := context.Background()
	var calls atomic.Int32
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": `{"test_cases":[{"title":"验收用例","covered_acceptance_item_ids":["ac-1","foreign","ac-1"]}]}`}}}, "usage": map[string]any{"total_tokens": 30}})
	}))
	defer provider.Close()
	h.Server.cfg.AI = openAISettings("test", "test-model", provider.URL)
	mux := http.NewServeMux()
	h.Server.RegisterTestCaseRoutes(mux)
	h.Handler = mux
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET acceptance_items='[{"id":"ac-1","text":"登录成功"}]'::json WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	path := "/api/v1/test-cases/drafts/generate"
	body := map[string]any{"work_item_id": h.ItemID, "acceptance_item_ids": []string{"ac-1"}}
	h.setSettings(t, `{"enabled_features":{"test.draft":false}}`)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", path, body), 403)
	if calls.Load() != 0 {
		t.Fatal("disabled feature reached provider")
	}
	h.setSettings(t, `{"monthly_token_budget":1}`)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", path, body), 429)
	if calls.Load() != 0 {
		t.Fatal("over-budget call reached provider")
	}
	h.setSettings(t, `{}`)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", path, map[string]any{"work_item_id": h.ItemID, "acceptance_item_ids": []string{"foreign"}}), 422)
	w := customFieldsRequest(h, h.Token, "POST", path, body)
	customFieldsStatus(t, w, 201)
	var draft map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &draft); err != nil {
		t.Fatal(err)
	}
	id := draft["id"].(string)
	payload := draft["payload"].(map[string]any)
	cases := payload["test_cases"].([]any)
	coverage := cases[0].(map[string]any)["covered_acceptance_item_ids"].([]any)
	if len(coverage) != 1 || coverage[0] != "ac-1" {
		t.Fatal(payload)
	}
	t.Cleanup(func() {
		h.Pool.Exec(ctx, `DELETE FROM draft_adoptions`)
		h.Pool.Exec(ctx, `DELETE FROM test_case_drafts`)
		h.Pool.Exec(ctx, `DELETE FROM test_cases`)
	})
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{}), 409)
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 1, "item_ids": []string{"foreign"}}), 422)
	var count int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM test_cases`).Scan(&count); err != nil || count != 0 {
		t.Fatal(count, err)
	}
	customFieldsStatus(t, customFieldsRequest(h, h.Token, "POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 1}), 200)
}
