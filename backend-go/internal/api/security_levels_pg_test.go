package api

import (
	"net/http"
	"strings"
	"testing"
)

func TestSecurityLevelsLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterSecurityLevelsRoutes(mux)
	h.Handler = mux
	const base = "/api/v1/security-levels"
	project := base + "/projects/" + h.ProjectID
	item := base + "/work-items/" + h.ItemID
	level := wikiObject(t, h, "POST", project, map[string]any{"name": "Restricted"}, 201)
	id := level["id"].(string)
	if level["allowed_roles"] != "owner,admin" {
		t.Fatal(level)
	}
	level = wikiObject(t, h, "PUT", base+"/"+id, map[string]any{"allowed_roles": "owner"}, 200)
	if level["allowed_roles"] != "owner" {
		t.Fatal(level)
	}
	list := customFieldsRequest(h, h.Token, "GET", project, nil)
	if list.Code != 200 || !strings.Contains(list.Body.String(), id) {
		t.Fatal(list.Code, list.Body.String())
	}
	wikiObject(t, h, "PUT", item, map[string]any{"security_level_id": id}, 200)
	wikiObject(t, h, "PUT", item, map[string]any{"security_level_id": "c00698d7-ae1c-4524-ab77-3330691d81d3"}, 404)
	if got := wikiObject(t, h, "GET", item, nil, 200); got["id"] != id {
		t.Fatal(got)
	}
	if got := wikiObject(t, h, "PUT", item, map[string]any{}, 200); got != nil {
		t.Fatal(got)
	}
	wikiObject(t, h, "PUT", item, map[string]any{"security_level_id": id}, 200)
	wikiObject(t, h, "DELETE", base+"/"+id, nil, 204)
	if got := wikiObject(t, h, "GET", item, nil, 200); got != nil {
		t.Fatal(got)
	}
}
