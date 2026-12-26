package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func processTemplateHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterProcessTemplatesRoutes(mux)
	h.Server.RegisterProcessesRoutes(mux)
	h.Handler = mux
	return h
}

func processTemplateObject(t *testing.T, w *httptest.ResponseRecorder, status int) map[string]any {
	t.Helper()
	if w.Code != status {
		t.Fatalf("status=%d want %d: %s", w.Code, status, w.Body.String())
	}
	if status == 204 {
		return nil
	}
	var out map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func processTemplateList(t *testing.T, w *httptest.ResponseRecorder) []map[string]any {
	t.Helper()
	if w.Code != 200 {
		t.Fatalf("status=%d want 200: %s", w.Code, w.Body.String())
	}
	var out []map[string]any
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func TestProcessTemplatesPG(t *testing.T) {
	h := processTemplateHarness(t)
	cleanupWizardExtras(t, h)
	ctx := context.Background()
	const base = "/api/v1/process-templates"
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, h.Token, method, path, body)
	}

	seeds := processTemplateList(t, do("GET", base, nil))
	if len(seeds) != 4 {
		t.Fatalf("seed process templates=%d want 4", len(seeds))
	}
	for _, seed := range seeds {
		if seed["is_system"] != true {
			t.Fatalf("seed is_system=%v", seed)
		}
		stages := seed["stages"].([]any)
		if len(stages) != 5 {
			t.Fatalf("seed stages=%d want 5", len(stages))
		}
		if stages[0].(map[string]any)["gate_role"] == nil {
			t.Fatalf("seed stage gate_role missing: %v", stages[0])
		}
	}
	if seeds[0]["name"] != "Scrum 迭代流程" && seeds[0]["name"] != "标准瀑布流程" && seeds[0]["name"] != "看板流程" && seeds[0]["name"] != "混合流程" {
		t.Fatalf("unexpected first seed: %v", seeds[0])
	}
	// A member cannot create, update or delete enterprise templates.
	if w := do("POST", base, map[string]any{"name": "Denied", "methodology": "scrum"}); w.Code != 403 {
		t.Fatalf("member create=%d %s", w.Code, w.Body.String())
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}

	// Validation: methodology enum, stage gate_role, gate_config keys, portfolio uuid.
	if w := do("POST", base, map[string]any{"name": "BadMethod", "methodology": "foo"}); w.Code != 422 {
		t.Fatalf("bad methodology=%d %s", w.Code, w.Body.String())
	}
	if w := do("POST", base, map[string]any{"name": "BadRole", "methodology": "scrum", "stages": []any{map[string]any{"name": "A", "stage_type": "analysis", "sort_order": 10, "gate_role": "bogus"}}}); w.Code != 422 {
		t.Fatalf("bad gate_role=%d %s", w.Code, w.Body.String())
	}
	if w := do("POST", base, map[string]any{"name": "BadGate", "methodology": "scrum", "gate_config": map[string]any{"unknown_key": true}}); w.Code != 422 {
		t.Fatalf("bad gate_config=%d %s", w.Code, w.Body.String())
	}
	if w := do("POST", base, map[string]any{"name": "BadPortfolio", "methodology": "scrum", "portfolio_id": "not-a-uuid"}); w.Code != 422 {
		t.Fatalf("bad portfolio=%d %s", w.Code, w.Body.String())
	}

	created := processTemplateObject(t, do("POST", base, map[string]any{
		"name": "企业迭代流程", "description": "初始", "methodology": "scrum",
		"stages":      []any{map[string]any{"name": "准备", "stage_type": "analysis", "sort_order": 10, "gate_role": "admin"}},
		"gate_config": map[string]any{"enforce_on_done": false, "enabled_clauses": []string{"dod_gate"}},
	}), 201)
	id := created["id"].(string)
	if created["version"] != float64(1) || created["is_system"] != false || created["is_active"] != true {
		t.Fatalf("created template=%v", created)
	}
	if w := do("POST", base, map[string]any{"name": "企业迭代流程", "methodology": "scrum"}); w.Code != 409 {
		t.Fatalf("duplicate name=%d %s", w.Code, w.Body.String())
	}
	if got := processTemplateObject(t, do("GET", base+"/"+id, nil), 200); got["id"] != id {
		t.Fatalf("detail=%v", got)
	}
	if w := do("GET", base+"/00000000-0000-0000-0000-000000000000", nil); w.Code != 404 {
		t.Fatalf("unknown detail=%d %s", w.Code, w.Body.String())
	}
	// System templates are immutable and undeletable.
	systemID := seeds[0]["id"].(string)
	if w := do("PUT", base+"/"+systemID, map[string]any{"description": "x"}); w.Code != 409 {
		t.Fatalf("system update=%d %s", w.Code, w.Body.String())
	}
	if w := do("DELETE", base+"/"+systemID, nil); w.Code != 409 {
		t.Fatalf("system delete=%d %s", w.Code, w.Body.String())
	}
	updated := processTemplateObject(t, do("PUT", base+"/"+id, map[string]any{"description": "更新", "is_active": false}), 200)
	if updated["version"] != float64(2) || updated["description"] != "更新" || updated["is_active"] != false {
		t.Fatalf("updated=%v", updated)
	}
	// active_only defaults to true and hides the inactive template.
	if list := processTemplateList(t, do("GET", base, nil)); len(list) != 4 {
		t.Fatalf("active list=%d want 4", len(list))
	}
	if list := processTemplateList(t, do("GET", base+"?active_only=0", nil)); len(list) != 5 {
		t.Fatalf("all list=%d want 5", len(list))
	}
	// Reactivate before using it as a source.
	processTemplateObject(t, do("PUT", base+"/"+id, map[string]any{"is_active": true}), 200)

	// Process creation from an enterprise template carries gate_role and policy.
	fromTemplate := processTemplateObject(t, do("POST", "/api/v1/processes/from-template", map[string]any{"project_id": h.ProjectID, "template_id": id}), 201)
	stages := fromTemplate["stages"].([]any)
	if len(stages) != 1 || stages[0].(map[string]any)["gate_role"] != "admin" {
		t.Fatalf("from-template stages=%v", stages)
	}
	if fromTemplate["methodology"] != "scrum" || fromTemplate["name"] != "企业迭代流程" {
		t.Fatalf("from-template process=%v", fromTemplate)
	}
	var dbGateRole string
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(gate_role,'') FROM process_stages WHERE process_id=$1::uuid`, fromTemplate["id"]).Scan(&dbGateRole); err != nil {
		t.Fatal(err)
	}
	if dbGateRole != "admin" {
		t.Fatalf("db gate_role=%q", dbGateRole)
	}
	// Built-in methodology templates also carry gate_role.
	builtin := processTemplateObject(t, do("POST", "/api/v1/processes/from-template", map[string]any{"project_id": h.ProjectID, "methodology": "waterfall"}), 201)
	builtinStages := builtinStages(builtin)
	if len(builtinStages) != 5 || builtinStages[0]["gate_role"] != "admin" {
		t.Fatalf("builtin stages=%v", builtinStages)
	}
	// Unknown template and the xor rule answer 422.
	if w := do("POST", "/api/v1/processes/from-template", map[string]any{"project_id": h.ProjectID, "template_id": "00000000-0000-0000-0000-000000000000"}); w.Code != 422 {
		t.Fatalf("unknown template=%d %s", w.Code, w.Body.String())
	}
	if w := do("POST", "/api/v1/processes/from-template", map[string]any{"project_id": h.ProjectID, "template_id": id, "methodology": "scrum"}); w.Code != 422 {
		t.Fatalf("both template_id and methodology=%d %s", w.Code, w.Body.String())
	}
	// A template referenced by a project process cannot be deleted.
	if w := do("DELETE", base+"/"+id, nil); w.Code != 409 || !strings.Contains(w.Body.String(), "引用") {
		t.Fatalf("referenced delete=%d %s", w.Code, w.Body.String())
	}
	other := processTemplateObject(t, do("POST", base, map[string]any{"name": "待删除流程", "methodology": "kanban"}), 201)
	otherID := other["id"].(string)
	if w := do("DELETE", base+"/"+otherID, nil); w.Code != 204 {
		t.Fatalf("delete=%d %s", w.Code, w.Body.String())
	}
	if w := do("GET", base+"/"+otherID, nil); w.Code != 404 {
		t.Fatalf("deleted detail=%d %s", w.Code, w.Body.String())
	}
}

func builtinStages(process map[string]any) []map[string]any {
	raw := process["stages"].([]any)
	out := make([]map[string]any, 0, len(raw))
	for _, entry := range raw {
		out = append(out, entry.(map[string]any))
	}
	return out
}
