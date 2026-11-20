package api

import (
	"context"
	"net/http"
	"strings"
	"testing"
)

func TestProjectTemplatesLifecyclePG(t *testing.T) {
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterProjectTemplatesRoutes(mux)
	h.Handler = mux
	base := "/api/v1/project-templates/"
	req := customFieldsRequest(h, h.Token, "POST", base, map[string]any{"name": "Custom"})
	if req.Code != 403 {
		t.Fatalf("member create: %d %s", req.Code, req.Body.String())
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE users SET role='admin' WHERE id=$1`, h.UserID); err != nil {
		t.Fatal(err)
	}
	obj := wikiObject(t, h, "POST", base, map[string]any{"name": "Custom", "workflow_config": map[string]any{}}, 201)
	if obj["template_type"] != "simple" || obj["workflow_config"] != nil {
		t.Fatal(obj)
	}
	id := obj["id"].(string)
	obj = wikiObject(t, h, "PUT", base+id, map[string]any{"is_active": false, "workflow_config": map[string]any{}}, 200)
	if obj["is_active"] != false || obj["workflow_config"] == nil {
		t.Fatal(obj)
	}
	wikiObject(t, h, "GET", base+id, nil, 200)
	for _, suffix := range []string{"", "?active_only=0"} {
		req = customFieldsRequest(h, h.Token, "GET", base+suffix, nil)
		if req.Code != 200 || strings.Contains(req.Body.String(), id) != (suffix != "") {
			t.Fatalf("list %s: %d %s", suffix, req.Code, req.Body.String())
		}
	}
	if _, err := h.Pool.Exec(context.Background(), `UPDATE project_templates SET is_system=true WHERE id=$1`, id); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "DELETE", base+id, nil, 403)
	if _, err := h.Pool.Exec(context.Background(), `UPDATE project_templates SET is_system=false WHERE id=$1`, id); err != nil {
		t.Fatal(err)
	}
	wikiObject(t, h, "DELETE", base+id, nil, 204)
	wikiObject(t, h, "GET", base+id, nil, 404)
}
