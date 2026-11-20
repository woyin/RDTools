package api

import (
	"context"
	"net/http"
	"testing"
)

func TestDashboardsPG(t *testing.T) {
	h := newAIHarness(t, openAISettings("", "", ""))
	mux := http.NewServeMux()
	h.Server.RegisterDashboardRoutes(mux)
	h.Handler = mux
	t.Cleanup(func() {
		_, err := h.Pool.Exec(context.Background(), `DELETE FROM dashboard_widgets WHERE dashboard_id IN(SELECT id FROM dashboards WHERE owner_id=$1::uuid)`, h.UserID)
		if err != nil {
			t.Error(err)
		}
		_, err = h.Pool.Exec(context.Background(), `DELETE FROM dashboards WHERE owner_id=$1::uuid`, h.UserID)
		if err != nil {
			t.Error(err)
		}
	})
	do := func(method, path string, body any) map[string]any {
		w := projectCRUDRequest(h, h.Token, method, path, body)
		want := 200
		if method == "POST" {
			want = 201
		}
		projectCRUDExpect(t, w, want)
		return projectCRUDObjectResult(t, w)
	}
	d := do("POST", "/api/v1/dashboards/", map[string]any{"name": "live", "project_id": h.ProjectID})
	base := "/api/v1/dashboards/" + d["id"].(string)
	do("PUT", base, map[string]any{"name": "changed"})
	if do("GET", base, nil)["name"] != "changed" {
		t.Fatal("update lost")
	}
	for _, kind := range []string{"chart_number", "chart_line", "chart_area", "chart_bar", "chart_pie", "chart_burndown", "custom_query", "list_recent"} {
		config := `{"template":"items_by_priority","project_id":"00000000-0000-0000-0000-000000000000"}`
		widget := do("POST", base+"/widgets", map[string]any{"title": kind, "widget_type": kind, "config": config})
		path := base + "/widgets/" + widget["id"].(string)
		response := do("GET", path+"/data", nil)
		data := response["data"].(map[string]any)
		if _, failed := data["error"]; failed {
			t.Fatal(response)
		}
		if kind == "chart_number" && data["value"] != float64(1) {
			t.Fatalf("live scope: %v", response)
		}
		if kind == "list_recent" && len(data["items"].([]any)) != 1 {
			t.Fatal(response)
		}
		do("PUT", path, map[string]any{"title": "updated"})
		projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "DELETE", path, nil), 204)
		projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", path+"/data", nil), 404)
	}
	other := newAIHarness(t, openAISettings("", "", ""))
	projectCRUDExpect(t, projectCRUDRequest(h, other.Token, "GET", base, nil), 404)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", base+"/widgets", nil), 200)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", "/api/v1/dashboards/?project_id="+h.ProjectID, nil), 200)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "DELETE", base, nil), 204)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", base, nil), 404)
}
