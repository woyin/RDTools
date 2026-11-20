package api

import (
	"context"
	"encoding/json"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"net/http"
	"testing"
)

func TestTestingPermissionsAndWorkflowPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterReleaseRoutes(mux)
	h.Server.RegisterTestRunRoutes(mux)
	h.Server.RegisterTestCaseRoutes(mux)
	h.Server.RegisterVersionRoutes(mux)
	h.Handler = mux
	ctx := context.Background()
	var outsider string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'outsider','outside@test.invalid',true,'member') RETURNING id::text`).Scan(&outsider); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, outsider, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	request := func(method, path string, body any, status int) map[string]any {
		w := customFieldsRequest(h, h.Token, method, path, body)
		customFieldsStatus(t, w, status)
		out := map[string]any{}
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		return out
	}
	for _, prefix := range []string{"releases", "test-runs", "test-cases"} {
		body := map[string]any{"project_id": h.ProjectID, "name": "x", "version": "1", "title": "x"}
		customFieldsStatus(t, customFieldsRequest(h, token, "POST", "/api/v1/"+prefix+"/", body), 403)
	}
	release := request("POST", "/api/v1/releases/", map[string]any{"project_id": h.ProjectID, "name": "发布", "version": "1"}, 201)
	id := release["id"].(string)
	if _, err = h.Pool.Exec(ctx, `INSERT INTO workflow_transitions(id,project_id,name,entity_type,from_status,to_status,is_active,role_required,sort_order,is_terminal,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'ready gate','release','planning','ready',true,'admin',0,false,now(),now())`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	request("PUT", "/api/v1/releases/"+id, map[string]any{"status": "released"}, 409)
	request("PUT", "/api/v1/releases/"+id, map[string]any{"status": "ready"}, 403)
	if _, err = h.Pool.Exec(ctx, `UPDATE workflow_transitions SET role_required='owner' WHERE project_id=$1::uuid`, h.ProjectID); err != nil {
		t.Fatal(err)
	}
	request("PUT", "/api/v1/releases/"+id, map[string]any{"status": "ready"}, 200)
	customFieldsStatus(t, customFieldsRequest(h, token, "GET", "/api/v1/releases/"+id, nil), 403)
	t.Cleanup(func() {
		h.Pool.Exec(ctx, `DELETE FROM workflow_transitions`)
		h.Pool.Exec(ctx, `DELETE FROM releases`)
		h.Pool.Exec(ctx, `DELETE FROM users WHERE id=$1::uuid`, outsider)
	})
}
