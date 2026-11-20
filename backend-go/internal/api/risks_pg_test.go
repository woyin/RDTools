package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestRisksLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body struct{ Messages []struct{ Content string } }
		if err := json.NewDecoder(r.Body).Decode(&body); err != nil || len(body.Messages) == 0 || !strings.Contains(body.Messages[0].Content, h.ItemTitle) {
			t.Error("missing project context")
		}
		content := `{"risks":[{"title":"Schedule pressure","severity":"high","evidence":{"delay":2}},{"type":"quality","severity":"critical","title":"Quality risk"}]}`
		writeJSON(w, 200, map[string]any{"choices": []any{map[string]any{"message": map[string]any{"content": content}, "finish_reason": "stop"}}})
	}))
	defer upstream.Close()
	h.Server.cfg.AI = openAISettings("risk-test", "test-model", upstream.URL)
	mux := http.NewServeMux()
	h.Server.RegisterRisksRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM risk_alerts WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
	project := "/api/v1/projects/" + h.ProjectID
	result := wikiObject(t, h, "POST", project+"/risk-dashboard", nil, 200)
	if result["total_risks"] != float64(2) || result["active_risks"] != float64(2) {
		t.Fatal(result)
	}
	top := result["top_risks"].([]any)
	risk := top[0].(map[string]any)
	if risk["severity"] != "critical" || top[1].(map[string]any)["evidence"] != `{"delay":2}` {
		t.Fatal(top)
	}
	id := risk["id"].(string)
	list := customFieldsRequest(h, h.Token, "GET", project+"/risks", nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Code, list.Body.String())
	}
	path := "/api/v1/projects/risks/" + id
	risk = wikiObject(t, h, "PUT", path+"/acknowledge", nil, 200)
	if risk["status"] != "acknowledged" || risk["acknowledged_by"] != h.UserID {
		t.Fatal(risk)
	}
	risk = wikiObject(t, h, "PUT", path+"/dismiss", nil, 200)
	if risk["status"] != "dismissed" || risk["acknowledged_by"] != h.UserID {
		t.Fatal(risk)
	}
	severity := "critical"
	page, err := h.Server.store.RiskAlertsForMCP(context.Background(), nil, &severity, nil, []string{h.ProjectID}, 1, 1)
	if err != nil || page.Total != 1 || page.PageSize != 1 || !strings.Contains(string(page.Items), id) {
		t.Fatal(page, err)
	}
	page, err = h.Server.store.RiskAlertsForMCP(context.Background(), nil, nil, nil, []string{}, 1, 20)
	if err != nil || page.Total != 0 || string(page.Items) != "[]" {
		t.Fatal(page, err)
	}
}
