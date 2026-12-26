package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"sync"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

func starterHarness(t *testing.T) *aiHarness {
	t.Helper()
	h := wikiHarness(t)
	cleanupWizardExtras(t, h)
	t.Cleanup(func() {
		ctx := context.Background()
		scope := ` IN(SELECT id FROM projects WHERE owner_id=$1::uuid)`
		for _, sql := range []string{
			`DELETE FROM releases WHERE project_id` + scope,
			`DELETE FROM test_cases WHERE project_id` + scope,
			`DELETE FROM sprint_items WHERE sprint_id IN(SELECT id FROM sprints WHERE project_id` + scope + `)`,
			`DELETE FROM sprints WHERE project_id` + scope,
			`DELETE FROM work_items WHERE project_id` + scope,
			`DELETE FROM milestones WHERE project_id` + scope,
		} {
			if _, err := h.Pool.Exec(ctx, sql, h.UserID); err != nil {
				t.Errorf("starter fixture cleanup %s: %v", sql, err)
			}
		}
	})
	mux := http.NewServeMux()
	h.Server.RegisterProjectCRUDRoutes(mux)
	h.Server.RegisterProjectTemplatesRoutes(mux)
	h.Server.RegisterWorkspaceRoutes(mux)
	h.Handler = mux
	return h
}

func starterUser(t *testing.T, h *aiHarness, role, org string) (string, string) {
	t.Helper()
	ctx := context.Background()
	var orgArg any
	if org != "" {
		orgArg = org
	}
	suffix := harnessSuffix(t)
	var id string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,$3,$4::uuid) RETURNING id::text`, "st-"+role+"-"+suffix, "st-"+role+"-"+suffix+"@example.test", role, orgArg).Scan(&id); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	return id, token
}

func starterCreateProject(t *testing.T, h *aiHarness, token, prefix string) string {
	t.Helper()
	suffix := harnessSuffix(t)
	w := projectCRUDRequest(h, token, "POST", "/api/v1/projects/", map[string]any{"name": "起始模板项目 " + suffix, "key": prefix + strings.ToUpper(suffix[:5])})
	projectCRUDExpect(t, w, 201)
	return projectCRUDObjectResult(t, w)["id"].(string)
}

func starterCount(t *testing.T, h *aiHarness, query string, args ...any) int {
	t.Helper()
	var n int
	if err := h.Pool.QueryRow(context.Background(), query, args...).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func starterProjectCounts(t *testing.T, h *aiHarness, projectID string) map[string]int {
	t.Helper()
	return map[string]int{
		"statuses":  starterCount(t, h, `SELECT count(*) FROM workflow_statuses WHERE project_id=$1::uuid`, projectID),
		"columns":   starterCount(t, h, `SELECT count(*) FROM kanban_columns WHERE board_id IN(SELECT id FROM kanban_boards WHERE project_id=$1::uuid)`, projectID),
		"processes": starterCount(t, h, `SELECT count(*) FROM development_processes WHERE project_id=$1::uuid`, projectID),
		"stages":    starterCount(t, h, `SELECT count(*) FROM process_stages s JOIN development_processes p ON p.id=s.process_id WHERE p.project_id=$1::uuid`, projectID),
		"gates":     starterCount(t, h, `SELECT count(*) FROM project_dod_policies WHERE project_id=$1::uuid`, projectID),
		"roles":     starterCount(t, h, `SELECT count(*) FROM role_permissions WHERE project_id=$1::uuid`, projectID),
		"apps":      starterCount(t, h, `SELECT count(*) FROM project_template_applications WHERE project_id=$1::uuid`, projectID),
	}
}

func TestProjectStarterTemplatesPG(t *testing.T) {
	h := starterHarness(t)
	ctx := context.Background()
	base := "/api/v1/projects/"
	blank := starterCreateProject(t, h, h.Token, "ST")

	// Preview lists active system templates with summarized items and marks the
	// blank project eligible.
	w := projectCRUDRequest(h, h.Token, "GET", base+blank+"/starter-templates", nil)
	projectCRUDExpect(t, w, 200)
	list := projectCRUDObjectResult(t, w)
	if list["eligible"] != true {
		t.Fatalf("blank eligible=%v", list)
	}
	templates, ok := list["templates"].([]any)
	if !ok || len(templates) < 4 {
		t.Fatalf("templates=%v", list["templates"])
	}
	var firstID, secondID string
	for i, raw := range templates {
		item := raw.(map[string]any)
		for _, field := range []string{"id", "name", "description", "items"} {
			if _, exists := item[field]; !exists {
				t.Fatalf("template missing %s: %v", field, item)
			}
		}
		if item["id"].(string) == "" || item["name"].(string) == "" || item["description"].(string) == "" {
			t.Fatalf("template fields empty: %v", item)
		}
		items := item["items"].([]any)
		if len(items) == 0 {
			t.Fatalf("template items empty: %v", item)
		}
		for _, entry := range items {
			if _, ok := entry.(string); !ok {
				t.Fatalf("template item not string: %v", entry)
			}
		}
		if i == 0 {
			firstID = item["id"].(string)
		}
		if i == 1 {
			secondID = item["id"].(string)
		}
	}
	if secondID == "" || secondID == firstID {
		t.Fatal("need two distinct active templates")
	}

	// Unauthenticated, malformed and unknown project paths.
	if w := projectCRUDRequest(h, "", "GET", base+blank+"/starter-templates", nil); w.Code != 401 {
		t.Fatalf("unauthenticated GET=%d %s", w.Code, w.Body.String())
	}
	if w := projectCRUDRequest(h, "", "POST", base+blank+"/starter-templates", map[string]any{"template_id": firstID}); w.Code != 401 {
		t.Fatalf("unauthenticated POST=%d %s", w.Code, w.Body.String())
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", base+"bad/starter-templates", nil), 422)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "GET", base+"00000000-0000-0000-0000-000000000000/starter-templates", nil), 404)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", base+blank+"/starter-templates", map[string]any{}), 422)
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", base+blank+"/starter-templates", map[string]any{"template_id": "bad"}), 422)

	// Viewer/member keep read access but only projects.administer may apply.
	viewerID, viewerToken := starterUser(t, h, "member", "")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'viewer')`, blank, viewerID); err != nil {
		t.Fatal(err)
	}
	viewerList := projectCRUDRequest(h, viewerToken, "GET", base+blank+"/starter-templates", nil)
	projectCRUDExpect(t, viewerList, 200)
	if projectCRUDObjectResult(t, viewerList)["eligible"] != true {
		t.Fatal("viewer preview should be eligible")
	}
	projectCRUDExpect(t, projectCRUDRequest(h, viewerToken, "POST", base+blank+"/starter-templates", map[string]any{"template_id": firstID}), 403)
	_, outsiderToken := starterUser(t, h, "member", "")
	projectCRUDExpect(t, projectCRUDRequest(h, outsiderToken, "GET", base+blank+"/starter-templates", nil), 403)
	projectCRUDExpect(t, projectCRUDRequest(h, outsiderToken, "POST", base+blank+"/starter-templates", map[string]any{"template_id": firstID}), 403)
	if counts := starterProjectCounts(t, h, blank); counts["apps"] != 0 || counts["processes"] != 0 {
		t.Fatalf("refused apply wrote data: %v", counts)
	}

	// Expected counts come from the existing preview endpoint.
	preview := wikiObject(t, h, "POST", "/api/v1/projects/preview-template", map[string]any{"template_id": firstID}, 200)
	expected := map[string]int{
		"statuses": len(preview["workflow_statuses"].([]any)),
		"columns":  len(preview["kanban_columns"].([]any)),
		"stages":   len(preview["process"].(map[string]any)["stages"].([]any)),
		"roles":    len(preview["role_permissions"].([]any)),
	}
	if expected["stages"] > 0 {
		expected["processes"] = 1
	}
	if len(preview["gate_policy"].(map[string]any)) > 0 {
		expected["gates"] = 1
	}

	// Owner applies the template; existing project members are preserved and no
	// real users or teams are invited or granted membership.
	membersBefore := starterCount(t, h, `SELECT count(*) FROM project_members WHERE project_id=$1::uuid`, blank)
	teamMembersBefore := starterCount(t, h, `SELECT count(*) FROM team_members`)
	apply := projectCRUDRequest(h, h.Token, "POST", base+blank+"/starter-templates", map[string]any{"template_id": firstID})
	projectCRUDExpect(t, apply, 200)
	appliedObj := projectCRUDObjectResult(t, apply)
	if appliedObj["template_id"] != firstID || appliedObj["applied"] != true {
		t.Fatalf("apply response=%v", appliedObj)
	}
	counts := starterProjectCounts(t, h, blank)
	for key, want := range expected {
		if counts[key] != want {
			t.Fatalf("applied %s=%d want %d (all=%v)", key, counts[key], want, counts)
		}
	}
	if counts["apps"] != 1 || counts["statuses"] != expected["statuses"] || counts["columns"] != expected["columns"] {
		t.Fatalf("applied counts=%v expected=%v", counts, expected)
	}
	var recordedTemplate, recordedBy string
	if err := h.Pool.QueryRow(ctx, `SELECT template_id::text,applied_by::text FROM project_template_applications WHERE project_id=$1::uuid`, blank).Scan(&recordedTemplate, &recordedBy); err != nil {
		t.Fatal(err)
	}
	if recordedTemplate != firstID || recordedBy != h.UserID {
		t.Fatalf("application record template=%s by=%s", recordedTemplate, recordedBy)
	}
	if membersBefore != starterCount(t, h, `SELECT count(*) FROM project_members WHERE project_id=$1::uuid`, blank) {
		t.Fatal("apply changed project members")
	}
	if teamMembersBefore != starterCount(t, h, `SELECT count(*) FROM team_members`) {
		t.Fatal("apply changed team members")
	}
	// The pre-existing member row stays intact.
	projectCRUDExpect(t, projectCRUDRequest(h, viewerToken, "GET", base+blank+"/starter-templates", nil), 200)
	afterApplyList := projectCRUDObjectResult(t, projectCRUDRequest(h, viewerToken, "GET", base+blank+"/starter-templates", nil))
	if afterApplyList["eligible"] != false {
		t.Fatalf("after apply eligible=%v", afterApplyList)
	}

	// Repeated same template is idempotent; another template is 409.
	repeat := projectCRUDRequest(h, h.Token, "POST", base+blank+"/starter-templates", map[string]any{"template_id": firstID})
	projectCRUDExpect(t, repeat, 200)
	repeated := projectCRUDObjectResult(t, repeat)
	if repeated["template_id"] != firstID || repeated["applied"] != false {
		t.Fatalf("repeat response=%v", repeated)
	}
	if after := starterProjectCounts(t, h, blank); after["statuses"] != counts["statuses"] || after["columns"] != counts["columns"] || after["processes"] != counts["processes"] || after["stages"] != counts["stages"] || after["gates"] != counts["gates"] || after["roles"] != counts["roles"] || after["apps"] != 1 {
		t.Fatalf("repeat wrote rows: before=%v after=%v", counts, after)
	}
	switchTemplate := projectCRUDRequest(h, h.Token, "POST", base+blank+"/starter-templates", map[string]any{"template_id": secondID})
	projectCRUDExpect(t, switchTemplate, 409)
	if after := starterProjectCounts(t, h, blank); after["apps"] != 1 || after["statuses"] != counts["statuses"] {
		t.Fatalf("switch template wrote rows: %v", after)
	}

	// Non-empty project: a work item makes eligibility false and apply 409.
	nonEmpty := starterCreateProject(t, h, h.Token, "NE")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO work_items(id,title,description,type,status,priority,clarification_questions,project_id,reporter_id) VALUES(gen_random_uuid(),$1,'','task','needs_triage','high','[]'::json,$2::uuid,$3::uuid)`, "已有事项 "+harnessSuffix(t), nonEmpty, h.UserID); err != nil {
		t.Fatal(err)
	}
	nonEmptyList := projectCRUDRequest(h, h.Token, "GET", base+nonEmpty+"/starter-templates", nil)
	projectCRUDExpect(t, nonEmptyList, 200)
	if projectCRUDObjectResult(t, nonEmptyList)["eligible"] != false {
		t.Fatal("non-empty project should not be eligible")
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", base+nonEmpty+"/starter-templates", map[string]any{"template_id": firstID}), 409)
	if counts := starterProjectCounts(t, h, nonEmpty); counts["apps"] != 0 || counts["processes"] != 0 || counts["gates"] != 0 || counts["roles"] != 0 || counts["statuses"] != 7 {
		t.Fatalf("non-empty project mutated: %v", counts)
	}
	if starterCount(t, h, `SELECT count(*) FROM work_items WHERE project_id=$1::uuid`, nonEmpty) != 1 {
		t.Fatal("non-empty work item changed")
	}

	// Custom workflow statuses or existing role overrides also block instead of
	// being overwritten.
	customStatus := starterCreateProject(t, h, h.Token, "CF")
	if _, err := h.Pool.Exec(ctx, `UPDATE workflow_statuses SET name='自定义待整理' WHERE project_id=$1::uuid AND key='needs_triage'`, customStatus); err != nil {
		t.Fatal(err)
	}
	customList := projectCRUDRequest(h, h.Token, "GET", base+customStatus+"/starter-templates", nil)
	projectCRUDExpect(t, customList, 200)
	if projectCRUDObjectResult(t, customList)["eligible"] != false {
		t.Fatal("custom workflow project should not be eligible")
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", base+customStatus+"/starter-templates", map[string]any{"template_id": firstID}), 409)
	if starterCount(t, h, `SELECT count(*) FROM workflow_statuses WHERE project_id=$1::uuid AND key='needs_triage' AND name='自定义待整理'`, customStatus) != 1 {
		t.Fatal("custom status was overwritten")
	}
	roleOverride := starterCreateProject(t, h, h.Token, "RO")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO role_permissions(id,project_id,role,resource,action,allowed,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'member','projects','view',true,now(),now())`, roleOverride); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, projectCRUDRequest(h, h.Token, "POST", base+roleOverride+"/starter-templates", map[string]any{"template_id": firstID}), 409)
	if starterCount(t, h, `SELECT count(*) FROM role_permissions WHERE project_id=$1::uuid`, roleOverride) != 1 {
		t.Fatal("existing role override changed")
	}

	// Unknown/inactive templates and escalating role configs are rejected
	// without writing anything.
	var inactiveTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}',false,false) RETURNING id::text`, "停用模板"+harnessSuffix(t)).Scan(&inactiveTemplate); err != nil {
		t.Fatal(err)
	}
	invalidTemplateProject := starterCreateProject(t, h, h.Token, "IV")
	for _, body := range []map[string]any{
		{"template_id": "00000000-0000-0000-0000-000000000000"},
		{"template_id": inactiveTemplate},
	} {
		w := projectCRUDRequest(h, h.Token, "POST", base+invalidTemplateProject+"/starter-templates", body)
		if w.Code != 422 || !strings.Contains(w.Body.String(), "template_id") {
			t.Fatalf("invalid template=%d %s", w.Code, w.Body.String())
		}
	}
	var ownerEscalation, finOpsEscalation string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"owner","resource":"projects","action":"administer","allowed":true}]}',false,true) RETURNING id::text`, "越权模板"+harnessSuffix(t)).Scan(&ownerEscalation); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"admin","resource":"ai_finops","action":"view","allowed":true}]}',false,true) RETURNING id::text`, "FinOps模板"+harnessSuffix(t)).Scan(&finOpsEscalation); err != nil {
		t.Fatal(err)
	}
	escalationProject := starterCreateProject(t, h, h.Token, "ES")
	for _, templateID := range []string{ownerEscalation, finOpsEscalation} {
		w := projectCRUDRequest(h, h.Token, "POST", base+escalationProject+"/starter-templates", map[string]any{"template_id": templateID})
		projectCRUDExpect(t, w, 422)
	}
	if counts := starterProjectCounts(t, h, escalationProject); counts["apps"] != 0 || counts["roles"] != 0 || counts["processes"] != 0 || counts["statuses"] != 7 {
		t.Fatalf("rejected templates wrote rows: %v", counts)
	}

	// A valid template role override is written as an allow/deny matrix row
	// without adding any real project member or team member.
	var roleTemplate string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO project_templates (id,name,description,template_type,icon,custom_fields_config,role_config,is_system,is_active) VALUES (gen_random_uuid(),$1,'','simple',NULL,'{"fields":[]}','{"permissions":[{"role":"member","resource":"processes","action":"view","allowed":false}]}',false,true) RETURNING id::text`, "角色模板"+harnessSuffix(t)).Scan(&roleTemplate); err != nil {
		t.Fatal(err)
	}
	roleProject := starterCreateProject(t, h, h.Token, "RT")
	roleApply := projectCRUDRequest(h, h.Token, "POST", base+roleProject+"/starter-templates", map[string]any{"template_id": roleTemplate})
	projectCRUDExpect(t, roleApply, 200)
	if projectCRUDObjectResult(t, roleApply)["applied"] != true {
		t.Fatalf("role template apply=%s", roleApply.Body.String())
	}
	var allowed bool
	if err := h.Pool.QueryRow(ctx, `SELECT allowed FROM role_permissions WHERE project_id=$1::uuid AND role='member' AND resource='processes' AND action='view'`, roleProject).Scan(&allowed); err != nil || allowed {
		t.Fatalf("role override allowed=%v err=%v", allowed, err)
	}
	if starterCount(t, h, `SELECT count(*) FROM project_members WHERE project_id=$1::uuid`, roleProject) != 0 {
		t.Fatal("template apply invited a real project member")
	}

	// Concurrent same-template calls serialize on the project row: one writes,
	// the other observes the application receipt and returns applied=false.
	concurrent := starterCreateProject(t, h, h.Token, "CN")
	start := make(chan struct{})
	codes := make([]int, 2)
	results := make([]map[string]any, 2)
	bodies := make([]string, 2)
	var wg sync.WaitGroup
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			<-start
			w := projectCRUDRequest(h, h.Token, "POST", base+concurrent+"/starter-templates", map[string]any{"template_id": firstID})
			codes[i] = w.Code
			bodies[i] = w.Body.String()
			if w.Code == 200 {
				_ = json.Unmarshal(w.Body.Bytes(), &results[i])
			}
		}(i)
	}
	close(start)
	wg.Wait()
	appliedTrue, appliedFalse := 0, 0
	for i, code := range codes {
		if code != 200 {
			t.Fatalf("concurrent call %d status=%d body=%s", i, code, bodies[i])
		}
		if results[i]["template_id"] != firstID {
			t.Fatalf("concurrent call %d response=%v", i, results[i])
		}
		if results[i]["applied"] == true {
			appliedTrue++
		} else if results[i]["applied"] == false {
			appliedFalse++
		}
	}
	if appliedTrue != 1 || appliedFalse != 1 {
		t.Fatalf("concurrent applied true=%d false=%d", appliedTrue, appliedFalse)
	}
	concurrentCounts := starterProjectCounts(t, h, concurrent)
	if concurrentCounts["apps"] != 1 || concurrentCounts["statuses"] != expected["statuses"] || concurrentCounts["columns"] != expected["columns"] || concurrentCounts["processes"] != expected["processes"] || concurrentCounts["stages"] != expected["stages"] || concurrentCounts["gates"] != expected["gates"] || concurrentCounts["roles"] != expected["roles"] {
		t.Fatalf("concurrent counts=%v expected=%v", concurrentCounts, expected)
	}

	// A minimal SQL-seeded project without default rows is still blank and
	// apply creates the template statuses, board columns, process and gates.
	var bareProject string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid) RETURNING id::text`, "裸项目 "+harnessSuffix(t), "BR"+strings.ToUpper(harnessSuffix(t)[:5]), h.UserID).Scan(&bareProject); err != nil {
		t.Fatal(err)
	}
	bareList := projectCRUDRequest(h, h.Token, "GET", base+bareProject+"/starter-templates", nil)
	projectCRUDExpect(t, bareList, 200)
	if projectCRUDObjectResult(t, bareList)["eligible"] != true {
		t.Fatal("bare blank project should be eligible")
	}
	bareApply := projectCRUDRequest(h, h.Token, "POST", base+bareProject+"/starter-templates", map[string]any{"template_id": firstID})
	projectCRUDExpect(t, bareApply, 200)
	if bareCounts := starterProjectCounts(t, h, bareProject); bareCounts["apps"] != 1 || bareCounts["statuses"] != expected["statuses"] || bareCounts["columns"] != expected["columns"] || bareCounts["processes"] != expected["processes"] {
		t.Fatalf("bare project counts=%v expected=%v", bareCounts, expected)
	}

	// Strict organization isolation rejects cross-organization access with 404
	// even when the outsider holds a project role.
	suffix := harnessSuffix(t)
	var orgA, orgB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),$1,'严格组织甲','strict',false) RETURNING id::text`, "ux13-org-a-"+suffix).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),$1,'严格组织乙','strict',false) RETURNING id::text`, "ux13-org-b-"+suffix).Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	_, orgAToken := starterUser(t, h, "member", orgA)
	orgBID, orgBToken := starterUser(t, h, "member", orgB)
	orgProject := starterCreateProject(t, h, orgAToken, "OA")
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, orgProject, orgBID); err != nil {
		t.Fatal(err)
	}
	projectCRUDExpect(t, projectCRUDRequest(h, orgAToken, "GET", base+orgProject+"/starter-templates", nil), 200)
	projectCRUDExpect(t, projectCRUDRequest(h, orgBToken, "GET", base+orgProject+"/starter-templates", nil), 404)
	projectCRUDExpect(t, projectCRUDRequest(h, orgBToken, "POST", base+orgProject+"/starter-templates", map[string]any{"template_id": firstID}), 404)
	projectCRUDExpect(t, projectCRUDRequest(h, orgAToken, "POST", base+orgProject+"/starter-templates", map[string]any{"template_id": firstID}), 200)
}
