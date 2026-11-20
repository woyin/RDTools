package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestAnalyticsAITextPG(t *testing.T) {
	calls := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]any
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
			t.Error(err)
		}
		if _, exists := body["response_format"]; exists {
			t.Error("text insights must not force JSON output")
		}
		calls++
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"finish_reason": "stop", "message": map[string]any{"content": "项目风险与下一步行动"}}}, "usage": map[string]any{"total_tokens": 25}})
	}))
	defer upstream.Close()
	h := newAIHarness(t, openAISettings("test-key", "gpt-test", upstream.URL))
	mux := http.NewServeMux()
	h.Server.RegisterAnalyticsRoutes(mux)
	h.Handler = mux
	path := "/api/v1/analytics/projects/" + h.ProjectID + "/ai-insights"
	w := projectCRUDRequest(h, h.Token, "POST", path, nil)
	projectCRUDExpect(t, w, 200)
	response := projectCRUDObjectResult(t, w)
	if response["insights"] != "项目风险与下一步行动" || calls != 1 {
		t.Fatal(response)
	}
	h.setSettings(t, `{"enabled_features":{"assistant":false}}`)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", path, nil), 403)
	if calls != 1 {
		t.Fatal("disabled feature called upstream")
	}
}
