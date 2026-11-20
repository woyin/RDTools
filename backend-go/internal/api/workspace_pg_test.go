package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"
)

func TestWorkspaceAnalyticsInsightsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterWorkspaceRoutes(mux)
	h.Server.RegisterAnalyticsRoutes(mux)
	h.Server.RegisterInsightsRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET owner_id=$2::uuid WHERE id=$1::uuid`, h.ItemID, h.UserID); err != nil {
		t.Fatal(err)
	}
	do := func(path string) map[string]any {
		w := projectCRUDRequest(h, h.Token, "GET", path, nil)
		projectCRUDExpect(t, w, 200)
		var v map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &v); err != nil {
			t.Fatal(err)
		}
		return v
	}
	summary := do("/api/v1/workspace/summary?limit_per_category=1")
	categories := summary["categories"].(map[string]any)
	if len(categories) != 6 {
		t.Fatalf("categories=%v", categories)
	}
	for _, key := range []string{"owned", "to_triage"} {
		category := categories[key].(map[string]any)
		if category["total"] != float64(1) || len(category["items"].([]any)) != 1 {
			t.Fatalf("%s=%v", key, category)
		}
	}
	overview := do("/api/v1/analytics/projects/" + h.ProjectID + "/overview")
	if overview["project"].(map[string]any)["id"] != h.ProjectID {
		t.Fatal(overview)
	}
	insights := do("/api/v1/insights/delivery?project_id=" + h.ProjectID)
	if insights["backlog_count"] != float64(1) {
		t.Fatal(insights)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE work_items SET status='closed',type='bug',requirement_kind='feature' WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	insights = do("/api/v1/insights/delivery?project_id=" + h.ProjectID)
	if insights["done_count"] != float64(1) || insights["backlog_count"] != float64(0) {
		t.Fatal(insights)
	}
	overview = do("/api/v1/analytics/projects/" + h.ProjectID + "/overview")
	if overview["requirements"].(map[string]any)["total"] != float64(1) || overview["issues"].(map[string]any)["by_type"].(map[string]any)["bug"] != float64(1) {
		t.Fatal(overview)
	}
	summary = do("/api/v1/workspace/summary")
	if summary["categories"].(map[string]any)["owned"].(map[string]any)["total"] != float64(0) {
		t.Fatal(summary)
	}
	for _, path := range []string{"/api/v1/workspace/summary?limit_per_category=0", "/api/v1/insights/delivery?project_id=bad", "/api/v1/analytics/projects/bad/overview"} {
		projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", path, nil), 422)
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	for _, path := range []string{"/api/v1/analytics/projects/" + h.ProjectID + "/overview", "/api/v1/insights/delivery?project_id=" + h.ProjectID} {
		projectCRUDExpect(t, projectCRUDRequest(h, other.Token, "GET", path, nil), 403)
	}
}
