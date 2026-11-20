package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestTestingDraftLifecyclePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": `{"test_cases":[{"title":"有效登录","steps":"输入凭据","expected_result":"登录成功"},{"title":"无效登录","expected_result":"拒绝"}]}`}}}, "usage": map[string]any{"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50}})
	}))
	defer provider.Close()
	h.Server.cfg.AI = openAISettings("test", "test-model", provider.URL)
	mux := http.NewServeMux()
	h.Server.RegisterTestCaseRoutes(mux)
	h.Handler = mux
	request := func(method, path string, body any, status int) map[string]any {
		w := customFieldsRequest(h, h.Token, method, path, body)
		customFieldsStatus(t, w, status)
		out := map[string]any{}
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	draft := request("POST", "/api/v1/test-cases/drafts/generate", map[string]any{"work_item_id": h.ItemID}, 201)
	id := draft["id"].(string)
	items := draft["payload"].(map[string]any)["test_cases"].([]any)
	first := items[0].(map[string]any)
	if first["item_id"] == nil {
		t.Fatal(draft)
	}
	t.Cleanup(func() {
		h.Pool.Exec(context.Background(), `DELETE FROM draft_adoptions`)
		h.Pool.Exec(context.Background(), `DELETE FROM test_case_drafts`)
		h.Pool.Exec(context.Background(), `DELETE FROM test_cases`)
	})
	request("GET", "/api/v1/test-cases/drafts/"+id, nil, 200)
	request("PUT", "/api/v1/test-cases/drafts/"+id, map[string]any{"expected_revision": 1, "items": []any{map[string]any{"item_id": first["item_id"], "title": "编辑后的登录", "steps": "步骤"}}}, 200)
	request("POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 1}, 409)
	adopted := request("POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 2, "operation_id": "accept-1"}, 200)
	if len(adopted["adopted_case_ids"].([]any)) != 1 {
		t.Fatal(adopted)
	}
	replay := request("POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 2, "operation_id": "accept-1"}, 200)
	if replay["replayed"] != true || replay["receipt_id"] != adopted["receipt_id"] {
		t.Fatal(replay)
	}
	request("POST", "/api/v1/test-cases/drafts/"+id+"/adopt", map[string]any{"expected_revision": 3, "operation_id": "accept-1"}, 409)
	request("PUT", "/api/v1/test-cases/drafts/"+id, map[string]any{"expected_revision": 3, "items": []any{map[string]any{"title": "禁止修改"}}}, 409)
	second := request("POST", "/api/v1/test-cases/drafts/generate", map[string]any{"work_item_id": h.ItemID}, 201)
	secondID := second["id"].(string)
	rejected := request("POST", "/api/v1/test-cases/drafts/"+secondID+"/reject", map[string]any{"feedback": "不符合要求", "operation_id": "reject-1", "expected_revision": 1}, 200)
	if rejected["accepted"] != false {
		t.Fatal(rejected)
	}
	request("POST", "/api/v1/test-cases/drafts/"+secondID+"/reject", map[string]any{"feedback": "不符合要求", "operation_id": "reject-1", "expected_revision": 1}, 200)
}
