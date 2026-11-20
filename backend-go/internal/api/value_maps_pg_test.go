package api

import (
	"context"
	"net/http"
	"testing"
)

func TestValueMapsAggregationPG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterValueMapsRoutes(mux)
	h.Handler = mux
	if _, err := h.Pool.Exec(context.Background(), `UPDATE work_items SET tags='goal:Other; value:Growth; metric:Revenue; persona:Users; metric:Revenue; requirement_type:user',priority='critical',status='done',completion_percentage=60 WHERE id=$1::uuid`, h.ItemID); err != nil {
		t.Fatal(err)
	}
	path := "/api/v1/value-map/projects/" + h.ProjectID
	result := wikiObject(t, h, "GET", path+"?outcome=Growth", nil, 200)
	summary := result["summary"].(map[string]any)
	if summary["weighted_value"] != float64(3) || summary["realization_rate"] != float64(1) || summary["at_risk_items"] != float64(1) {
		t.Fatal(summary)
	}
	nodes := result["nodes"].([]any)
	if len(nodes) != 2 || len(result["links"].([]any)) != 1 {
		t.Fatal(result)
	}
	node := nodes[0].(map[string]any)
	if node["outcome"] != "Growth" || len(node["metrics"].([]any)) != 1 || node["ba_type_counts"].(map[string]any)["user"] != float64(1) {
		t.Fatal(node)
	}
	filtered := wikiObject(t, h, "GET", path+"?outcome=Other", nil, 200)
	if len(filtered["nodes"].([]any)) != 0 || len(filtered["available_outcomes"].([]any)) != 1 {
		t.Fatal(filtered)
	}
}
