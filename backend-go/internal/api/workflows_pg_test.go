package api

import (
	"context"
	"net/http"
	"strings"
	"testing"
)

func TestWorkflowsLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterWorkflowsRoutes(mux)
	h.Handler = mux
	const base = "/api/v1/workflows"
	query := "?project_id=" + h.ProjectID
	catalog := customFieldsRequest(h, h.Token, "GET", base+"/statuses"+query, nil)
	if catalog.Code != 200 || !strings.Contains(catalog.Body.String(), "needs_triage") {
		t.Fatal(catalog.Code, catalog.Body.String())
	}
	status := wikiObject(t, h, "POST", base+"/statuses", map[string]any{"project_id": h.ProjectID, "key": "queued", "name": " Queued ", "category": "todo"}, 201)
	if status["name"] != "Queued" || status["position"] != float64(100) {
		t.Fatal(status)
	}
	statusPath := base + "/statuses/" + status["id"].(string)
	transition := wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "entity_type": "work_item", "from_status": "needs_triage", "to_status": "queued", "name": "Queue", "node_position_x": 15}, 201)
	path := base + "/" + transition["id"].(string)
	transition = wikiObject(t, h, "PUT", path, map[string]any{"name": "Route"}, 200)
	if transition["name"] != "Route" {
		t.Fatal(transition)
	}
	list := customFieldsRequest(h, h.Token, "GET", base+"/"+query, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), "Route") {
		t.Fatal(list.Code, list.Body.String())
	}
	graph := wikiObject(t, h, "GET", base+"/graph"+query, nil, 200)
	nodes := graph["nodes"].([]any)
	if len(nodes) != 2 || nodes[0].(map[string]any)["position_x"] != float64(15) || nodes[1].(map[string]any)["is_terminal"] != true {
		t.Fatal(graph)
	}
	wikiObject(t, h, "DELETE", path, nil, 204)
	status = wikiObject(t, h, "PUT", statusPath, map[string]any{"is_active": false}, 200)
	if status["is_active"] != false {
		t.Fatal(status)
	}
	wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "entity_type": "work_item", "from_status": "needs_triage", "to_status": "queued", "name": "Disabled"}, 422)
	template := customFieldsRequest(h, h.Token, "POST", base+"/from-template", map[string]any{"project_id": h.ProjectID, "entity_type": "release"})
	if template.Code != 200 || !strings.Contains(template.Body.String(), "进入发布准备") {
		t.Fatal(template.Code, template.Body.String())
	}
	t.Cleanup(func() {
		if _, err := h.Pool.Exec(context.Background(), `DELETE FROM workflow_transitions WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
			t.Error(err)
		}
	})
}
