package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestTestingAISummariesPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			ResponseFormat json.RawMessage `json:"response_format"`
			Messages       []struct {
				Content string `json:"content"`
			} `json:"messages"`
		}
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Error(err)
			w.WriteHeader(400)
			return
		}
		if len(body.ResponseFormat) > 0 {
			t.Error("pure text request must omit response_format")
			w.WriteHeader(400)
			return
		}
		text := "真实上游质量总结"
		if len(body.Messages) > 0 && strings.Contains(body.Messages[0].Content, "发布说明") {
			text = "真实上游发布说明"
		}
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": text}}}, "usage": map[string]any{"total_tokens": 50}})
	}))
	defer provider.Close()
	h.Server.cfg.AI = openAISettings("test", "test-model", provider.URL)
	mux := http.NewServeMux()
	h.Server.RegisterReleaseRoutes(mux)
	h.Server.RegisterTestRunRoutes(mux)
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
	release := request("POST", "/api/v1/releases/", map[string]any{"project_id": h.ProjectID, "name": "发布", "version": "1"}, 201)
	releaseID := release["id"].(string)
	notes := request("POST", "/api/v1/releases/"+releaseID+"/notes/draft", map[string]any{}, 200)
	if notes["notes"] != "真实上游发布说明" {
		t.Fatal(notes)
	}
	run := request("POST", "/api/v1/test-runs/", map[string]any{"project_id": h.ProjectID, "name": "执行"}, 201)
	id := run["id"].(string)
	draft := request("POST", "/api/v1/test-runs/"+id+"/summary", map[string]any{}, 200)
	if draft["summary"] != "真实上游质量总结" {
		t.Fatal(draft)
	}
	current := request("GET", "/api/v1/test-runs/"+id, nil, 200)
	if current["summary"] != nil || draft["adopted"] != false {
		t.Fatal(current, draft)
	}
	adopted := request("POST", "/api/v1/test-runs/"+id+"/summary/adopt", map[string]any{"summary": draft["summary"], "draft_id": draft["draft_id"], "expected_revision": 1}, 200)
	if adopted["summary"] != draft["summary"] {
		t.Fatal(adopted)
	}
	request("POST", "/api/v1/test-runs/"+id+"/summary/adopt", map[string]any{"summary": draft["summary"], "draft_id": draft["draft_id"], "expected_revision": 1}, 409)
	t.Cleanup(func() {
		h.Pool.Exec(context.Background(), `DELETE FROM release_items`)
		h.Pool.Exec(context.Background(), `DELETE FROM releases`)
		h.Pool.Exec(context.Background(), `DELETE FROM test_runs`)
	})
}
