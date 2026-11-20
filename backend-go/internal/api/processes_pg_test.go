package api

import (
	"net/http"
	"strings"
	"testing"
)

func TestProcessesLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterProcessesRoutes(mux)
	h.Handler = mux
	const base = "/api/v1/processes"
	created := wikiObject(t, h, "POST", base+"/", map[string]any{"project_id": h.ProjectID, "name": "Review", "stages": []any{map[string]any{"name": "Ready", "sort_order": 20}}}, 201)
	id := created["id"].(string)
	path := base + "/" + id
	if created["methodology"] != "scrum" || created["status"] != "draft" || len(created["stages"].([]any)) != 1 {
		t.Fatal(created)
	}
	stage := wikiObject(t, h, "POST", path+"/stages", map[string]any{"name": "Start", "sort_order": 10, "wip_limit": 3}, 201)
	stagePath := path + "/stages/" + stage["id"].(string)
	stage = wikiObject(t, h, "PUT", stagePath, map[string]any{"wip_limit": nil}, 200)
	if stage["wip_limit"] != nil {
		t.Fatal(stage)
	}
	details := wikiObject(t, h, "GET", path, nil, 200)
	if details["stages"].([]any)[0].(map[string]any)["name"] != "Start" {
		t.Fatal(details)
	}
	updated := wikiObject(t, h, "PUT", path, map[string]any{"status": "active"}, 200)
	if updated["status"] != "active" {
		t.Fatal(updated)
	}
	list := customFieldsRequest(h, h.Token, "GET", base+"/?project_id="+h.ProjectID, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Code, list.Body.String())
	}
	wikiObject(t, h, "DELETE", stagePath, nil, 204)
	wikiObject(t, h, "DELETE", path, nil, 204)
	wikiObject(t, h, "GET", path, nil, 404)
	template := wikiObject(t, h, "POST", base+"/from-template", map[string]any{"project_id": h.ProjectID, "methodology": "hybrid"}, 201)
	if len(template["stages"].([]any)) != 5 || template["status"] != "active" {
		t.Fatal(template)
	}
	wikiObject(t, h, "DELETE", base+"/"+template["id"].(string), nil, 204)
}
