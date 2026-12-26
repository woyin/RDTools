package api

import (
	"context"
	"net/http"
	"net/http/httptest"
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

func wizardHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	mux := http.NewServeMux()
	h.Server.RegisterProjectTemplatesRoutes(mux)
	h.Server.RegisterProjectCRUDRoutes(mux)
	h.Server.RegisterProcessesRoutes(mux)
	h.Server.RegisterProcessTemplatesRoutes(mux)
	h.Handler = mux
	return h
}

func TestProjectWizardFromTemplatePG(t *testing.T) {
	h := wizardHarness(t)
	cleanupWizardExtras(t, h)
	ctx := context.Background()
	const waterfallTemplate = "20261224-0047-4000-8000-000000000001"
	do := func(method, path string, body any) *httptest.ResponseRecorder {
		return customFieldsRequest(h, h.Token, method, path, body)
	}

	// Preview is read-only and requires a logged-in user.
	preview := wikiObject(t, h, "POST", "/api/v1/projects/preview-template", map[string]any{"template_id": waterfallTemplate}, 200)
	if preview["template_type"] != "waterfall" || len(preview["workflow_statuses"].([]any)) != 7 || len(preview["kanban_columns"].([]any)) != 4 {
		t.Fatalf("preview=%v", preview)
	}
	process := preview["process"].(map[string]any)
	if process["methodology"] != "waterfall" || len(process["stages"].([]any)) != 5 {
		t.Fatalf("preview process=%v", process)
	}
	if process["stages"].([]any)[0].(map[string]any)["gate_role"] != "admin" {
		t.Fatalf("preview stage gate_role=%v", process["stages"])
	}
	if preview["gate_policy"].(map[string]any)["enforce_on_done"] != true || len(preview["role_permissions"].([]any)) != 0 {
		t.Fatalf("preview gate/roles=%v", preview)
	}
	if w := do("POST", "/api/v1/projects/preview-template", map[string]any{"template_id": "00000000-0000-0000-0000-000000000000"}); w.Code != 422 || !strings.Contains(w.Body.String(), "template_id") {
		t.Fatalf("preview unknown=%d %s", w.Code, w.Body.String())
	}
	var inactiveTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}',false,false) RETURNING id::text`, "停用模板"+harnessSuffix(t)).Scan(&inactiveTemplate); err != nil {
		t.Fatal(err)
	}
	if w := do("POST", "/api/v1/projects/preview-template", map[string]any{"template_id": inactiveTemplate}); w.Code != 422 {
		t.Fatalf("preview inactive=%d %s", w.Code, w.Body.String())
	}

	// Creating a project from the waterfall template applies every section in one transaction.
	suffix := harnessSuffix(t)
	created := wikiObject(t, h, "POST", "/api/v1/projects/", map[string]any{"name": "向导项目 " + suffix, "key": "WZ" + strings.ToUpper(suffix[:5]), "template_id": waterfallTemplate}, 201)
	projectID := created["id"].(string)
	applied := created["template_applied"].(map[string]any)
	if len(applied["workflow_statuses"].([]any)) != 7 || len(applied["kanban_columns"].([]any)) != 4 || len(applied["stages"].([]any)) != 5 {
		t.Fatalf("template_applied=%v", applied)
	}
	if applied["process_id"] == nil || applied["gate_policy"].(map[string]any)["enforce_on_done"] != true {
		t.Fatalf("template_applied process/gate=%v", applied)
	}
	counts := map[string]int{}
	for name, sql := range map[string]string{
		"statuses":  `SELECT count(*) FROM workflow_statuses WHERE project_id=$1::uuid`,
		"columns":   `SELECT count(*) FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`,
		"processes": `SELECT count(*) FROM development_processes WHERE project_id=$1::uuid`,
		"stages":    `SELECT count(*) FROM process_stages s JOIN development_processes p ON p.id=s.process_id WHERE p.project_id=$1::uuid`,
		"gates":     `SELECT count(*) FROM project_dod_policies WHERE project_id=$1::uuid AND enforce_on_done`,
	} {
		var n int
		if err := h.Pool.QueryRow(ctx, sql, projectID).Scan(&n); err != nil {
			t.Fatal(err)
		}
		counts[name] = n
	}
	if counts["statuses"] != 7 || counts["columns"] != 4 || counts["processes"] != 1 || counts["stages"] != 5 || counts["gates"] != 1 {
		t.Fatalf("applied counts=%v", counts)
	}
	var missingGateRole int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM process_stages s JOIN development_processes p ON p.id=s.process_id WHERE p.project_id=$1::uuid AND s.gate_role IS NULL`, projectID).Scan(&missingGateRole); err != nil {
		t.Fatal(err)
	}
	if missingGateRole != 0 {
		t.Fatalf("stages missing gate_role=%d", missingGateRole)
	}

	// Unknown template rolls back before anything is written.
	unknownName := "未知模板项目 " + suffix
	if w := do("POST", "/api/v1/projects/", map[string]any{"name": unknownName, "template_id": "00000000-0000-0000-0000-000000000000"}); w.Code != 422 {
		t.Fatalf("unknown template create=%d %s", w.Code, w.Body.String())
	}
	var orphan int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM projects WHERE name=$1`, unknownName).Scan(&orphan); err != nil {
		t.Fatal(err)
	}
	if orphan != 0 {
		t.Fatalf("unknown template leaked %d projects", orphan)
	}

	// An owner row in role_config is rejected as an escalation.
	var escalationTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"owner","resource":"projects","action":"administer","allowed":true}]}',false,true) RETURNING id::text`, "越权模板 "+suffix).Scan(&escalationTemplate); err != nil {
		t.Fatal(err)
	}
	escalationName := "越权项目 " + suffix
	if w := do("POST", "/api/v1/projects/", map[string]any{"name": escalationName, "template_id": escalationTemplate}); w.Code != 422 {
		t.Fatalf("owner role escalation=%d %s", w.Code, w.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM projects WHERE name=$1`, escalationName).Scan(&orphan); err != nil {
		t.Fatal(err)
	}
	if orphan != 0 {
		t.Fatal("escalation template created a project")
	}
	// Granting an explicit-only resource the creator does not hold is rejected too.
	var finOpsTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"admin","resource":"ai_finops","action":"view","allowed":true}]}',false,true) RETURNING id::text`, "FinOps模板 "+suffix).Scan(&finOpsTemplate); err != nil {
		t.Fatal(err)
	}
	if w := do("POST", "/api/v1/projects/", map[string]any{"name": "FinOps项目 " + suffix, "template_id": finOpsTemplate}); w.Code != 422 {
		t.Fatalf("ai_finops escalation=%d %s", w.Code, w.Body.String())
	}

	// A valid role override lands in role_permissions with the template value.
	var roleTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"member","resource":"processes","action":"view","allowed":false}]}',false,true) RETURNING id::text`, "角色模板 "+suffix).Scan(&roleTemplate); err != nil {
		t.Fatal(err)
	}
	roleProject := wikiObject(t, h, "POST", "/api/v1/projects/", map[string]any{"name": "角色项目 " + suffix, "key": "RL" + strings.ToUpper(suffix[:5]), "template_id": roleTemplate}, 201)
	roleProjectID := roleProject["id"].(string)
	var allowed bool
	if err := h.Pool.QueryRow(ctx, `SELECT allowed FROM role_permissions WHERE project_id=$1::uuid AND role='member' AND resource='processes' AND action='view'`, roleProjectID).Scan(&allowed); err != nil {
		t.Fatal(err)
	}
	if allowed {
		t.Fatal("role override allowed=true want false")
	}
	// A mid-transaction failure (a stage without a name) rolls the project back.
	var brokenTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,process_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"methodology":"scrum","stages":[{"stage_type":"analysis"}]}',false,true) RETURNING id::text`, "坏流程模板 "+suffix).Scan(&brokenTemplate); err != nil {
		t.Fatal(err)
	}
	brokenName := "回滚项目 " + suffix
	if w := do("POST", "/api/v1/projects/", map[string]any{"name": brokenName, "key": "RB" + strings.ToUpper(suffix[:5]), "template_id": brokenTemplate}); w.Code == 201 {
		t.Fatalf("broken template unexpectedly created project: %s", w.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM projects WHERE name=$1`, brokenName).Scan(&orphan); err != nil {
		t.Fatal(err)
	}
	if orphan != 0 {
		t.Fatalf("broken template leaked %d projects", orphan)
	}
}
