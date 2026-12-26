package api

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/security"
)

// TestAICrossOrganizationIsolationPG proves the strict-organization boundary on
// every AI, search and AI-governance path that previously relied on the project
// permission cell alone (rdguardqa R1 and the same-class AI routes). A member
// of two organizations is refused with 404 on another tenant's project and on
// an unattributed project, while a same-organization caller keeps access.
func TestAICrossOrganizationIsolationPG(t *testing.T) {
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		content := "{\"summary\":\"摘要\",\"key_points\":[\"要点\"]}"
		if strings.Contains(string(body), "RQL") {
			content = "{\"rql\":\"priority = high\",\"explanation\":\"ok\",\"confidence\":0.9}"
		}
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(w, "{\"choices\":[{\"message\":{\"role\":\"assistant\",\"content\":%s}}]}", strconv.Quote(content))
	}))
	defer upstream.Close()

	h := newAICorePG(t, openAISettings("test-key", "gpt-4o-mini", upstream.URL))
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	suffix := harnessSuffix(t)

	var orgA, orgB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),$1,'严格组织甲','strict',false) RETURNING id::text`, "ai-org-a-"+suffix).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode,scim_enabled) VALUES(gen_random_uuid(),$1,'严格组织乙','strict',false) RETURNING id::text`, "ai-org-b-"+suffix).Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	seedUser := func(name, org string) (string, string) {
		t.Helper()
		var id string
		var orgArg any
		if org != "" {
			orgArg = org
		}
		if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,'member',$3::uuid) RETURNING id::text`, "ai-"+name+"-"+suffix, "ai-"+name+"-"+suffix+"@example.test", orgArg).Scan(&id); err != nil {
			t.Fatal(err)
		}
		token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
		if err != nil {
			t.Fatal(err)
		}
		return id, token
	}
	userA, tokenA := seedUser("a", orgA)
	userB, tokenB := seedUser("b", orgB)
	orgless, orglessToken := seedUser("orgless", "")
	seedProject := func(name, key, owner string, org any) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid,$4::uuid) RETURNING id::text`, name+" "+suffix, key+suffix[:4], owner, org).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	projectA := seedProject("甲项目", "AIP", userA, orgA)
	projectB := seedProject("乙项目", "AIO", userB, orgB)
	// An unattributed project (NULL organization) owned by the strict tenant.
	projectNull := seedProject("无组织项目", "AIN", userA, nil)
	seedItem := func(project, reporter, title, priority string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,number,reporter_id,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,$2,'task','needs_triage',$3,101,$4::uuid,'[]'::json) RETURNING id::text`, project, title, priority, reporter).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	itemA := seedItem(projectA, userA, "甲事项 "+suffix, "high")
	secretToken := "secret" + suffix
	itemB := seedItem(projectB, userB, "跨组织秘密事项 "+secretToken, "high")
	itemNull := seedItem(projectNull, userA, "无组织事项 "+suffix, "high")
	// userA holds the owner role on all three projects, so only the strict
	// organization boundary can refuse the cross-organization calls.
	for _, project := range []string{projectA, projectB, projectNull} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, project, userA); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectNull, orgless); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, projectB, userB); err != nil {
		t.Fatal(err)
	}
	// Shared contexts: one per tenant and one unattributed global entry.
	seedContext := func(project, portfolio any, title string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO shared_contexts(id,project_id,portfolio_id,title,category,content,source_url,version,is_active,created_by,updated_by) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,'domain_rule','规则','',1,true,$4::uuid,$4::uuid) RETURNING id::text`, project, portfolio, title, h.UserID).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	ctxA := seedContext(projectA, nil, "甲共享上下文 "+suffix)
	ctxB := seedContext(projectB, nil, "乙共享上下文 "+suffix)
	ctxGlobal := seedContext(nil, nil, "全局共享上下文 "+suffix)
	// Drafts in the other tenant's project, created by the platform admin.
	seedDraft := func(project, kind string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO ai_drafts(id,project_id,created_by,kind,payload_schema_version,payload,revision,prompt_version,status) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,1,'{}'::json,1,'v1','pending') RETURNING id::text`, project, h.UserID, kind).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	sdlcDraftB := seedDraft(projectB, "sdlc")
	sdlcDraftA := seedDraft(projectA, "sdlc")
	refineDraftB := seedDraft(projectB, "requirement_refinement")

	do := func(token, method, path string, body any) *httptest.ResponseRecorder {
		t.Helper()
		return customFieldsRequest(h, token, method, path, body)
	}
	expect := func(token, method, path string, body any, want int, label string) {
		t.Helper()
		w := do(token, method, path, body)
		if w.Code != want {
			t.Fatalf("%s %s %s: got %d want %d: %s", label, method, path, w.Code, want, w.Body.String())
		}
	}

	// 1. Cross-organization and unattributed projects are refused with 404 on
	// every AI/search/governance path.
	for _, project := range []string{projectB, projectNull} {
		expect(tokenA, "POST", "/api/v1/search/nl-query", map[string]any{"project_id": project, "query": "high"}, 404, "nl-query")
		expect(tokenA, "GET", "/api/v1/ai/decision-metrics?project_id="+project, nil, 404, "decision-metrics")
		expect(tokenA, "GET", "/api/v1/projects/"+project+"/ai-features", nil, 404, "ai-features")
		expect(tokenA, "POST", "/api/v1/ai-platform/projects/"+project+"/hybrid-search", map[string]any{"query": "x"}, 404, "hybrid-search")
		expect(tokenA, "GET", "/api/v1/search/?q=x&project_id="+project, nil, 404, "global-search")
		expect(tokenA, "GET", "/api/v1/search/quick?q=x&project_id="+project, nil, 404, "quick-search")
		expect(tokenA, "GET", "/api/v1/ai-governance/shared-contexts?project_id="+project, nil, 404, "shared-contexts-list")
		expect(tokenA, "POST", "/api/v1/ai-governance/shared-contexts", map[string]any{"project_id": project, "title": "越权", "content": "x"}, 404, "shared-contexts-create")
		expect(tokenA, "POST", "/api/v1/ai/project-reports/drafts", map[string]any{"project_id": project, "report_type": "pilot"}, 404, "report-draft")
		expect(tokenA, "GET", "/api/v1/ai-sdlc/drafts?project_id="+project, nil, 404, "sdlc-drafts-list")
	}
	expect(tokenA, "GET", "/api/v1/ai-governance/work-items/"+itemB+"/dod-checks", nil, 404, "work-item-governance")
	expect(tokenA, "GET", "/api/v1/ai-governance/work-items/"+itemNull+"/dod-checks", nil, 404, "work-item-governance-unattributed")
	expect(tokenA, "GET", "/api/v1/ai-sdlc/drafts/"+sdlcDraftB, nil, 404, "sdlc-draft-get")
	expect(tokenA, "PUT", "/api/v1/ai-sdlc/drafts/"+sdlcDraftB, map[string]any{"expected_revision": 1, "test_cases": []any{}}, 404, "sdlc-draft-update")
	expect(tokenA, "PUT", "/api/v1/work-items/ai-drafts/"+refineDraftB+"/refinement", map[string]any{"expected_revision": 1, "suggestions": map[string]any{}}, 404, "refinement-review")
	expect(tokenA, "POST", "/api/v1/work-items/ai-drafts/"+refineDraftB+"/refinement/decision", map[string]any{"decision": "accept", "expected_revision": 1}, 404, "refinement-decide")
	expect(tokenA, "PUT", "/api/v1/ai-governance/shared-contexts/"+ctxB, map[string]any{"project_id": projectB, "title": "越权改", "content": "x", "is_active": true}, 404, "shared-contexts-update")
	expect(tokenA, "DELETE", "/api/v1/ai-governance/shared-contexts/"+ctxB, nil, 404, "shared-contexts-delete")

	// 2. The same caller keeps access inside its own organization.
	expect(tokenA, "POST", "/api/v1/search/nl-query", map[string]any{"project_id": projectA, "query": "high"}, 200, "own nl-query")
	expect(tokenA, "GET", "/api/v1/ai/decision-metrics?project_id="+projectA, nil, 200, "own decision-metrics")
	expect(tokenA, "GET", "/api/v1/projects/"+projectA+"/ai-features", nil, 200, "own ai-features")
	expect(tokenA, "POST", "/api/v1/ai-platform/projects/"+projectA+"/hybrid-search", map[string]any{"query": "x"}, 200, "own hybrid-search")
	expect(tokenA, "GET", "/api/v1/search/?q=x&project_id="+projectA, nil, 200, "own global-search")
	expect(tokenA, "GET", "/api/v1/search/quick?q=x&project_id="+projectA, nil, 200, "own quick-search")
	expect(tokenA, "GET", "/api/v1/ai-governance/work-items/"+itemA+"/dod-checks", nil, 200, "own work-item-governance")
	expect(tokenA, "GET", "/api/v1/ai-sdlc/drafts/"+sdlcDraftA, nil, 200, "own sdlc-draft-get")
	expect(tokenA, "GET", "/api/v1/ai-sdlc/drafts?project_id="+projectA, nil, 200, "own sdlc-drafts-list")
	expect(tokenA, "POST", "/api/v1/ai-governance/shared-contexts", map[string]any{"project_id": projectA, "title": "甲新建", "content": "x"}, 201, "own shared-contexts-create")

	// 3. The shared-context list is confined to the caller's organization: the
	// other tenant's entry and the unattributed global entry stay hidden.
	listContexts := func(token string) []map[string]any {
		t.Helper()
		w := do(token, "GET", "/api/v1/ai-governance/shared-contexts", nil)
		if w.Code != 200 {
			t.Fatalf("list shared contexts: %d %s", w.Code, w.Body.String())
		}
		var rows []map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &rows); err != nil {
			t.Fatal(err)
		}
		return rows
	}
	ids := func(rows []map[string]any) map[string]bool {
		seen := map[string]bool{}
		for _, row := range rows {
			seen[row["id"].(string)] = true
		}
		return seen
	}
	if seen := ids(listContexts(tokenA)); !seen[ctxA] || seen[ctxB] || seen[ctxGlobal] {
		t.Fatalf("strict tenant A shared contexts: %v", seen)
	}
	if seen := ids(listContexts(tokenB)); !seen[ctxB] || seen[ctxA] || seen[ctxGlobal] {
		t.Fatalf("strict tenant B shared contexts: %v", seen)
	}
	if seen := ids(listContexts(h.Token)); !seen[ctxA] || !seen[ctxB] || !seen[ctxGlobal] {
		t.Fatalf("admin shared contexts: %v", seen)
	}
	// A strict caller may not create an unattributed (global) entry.
	expect(tokenA, "POST", "/api/v1/ai-governance/shared-contexts", map[string]any{"title": "全局", "content": "x"}, 403, "global shared-contexts-create")

	// 4. Cross-project RQL search and export stay inside the organization.
	rqlBody := map[string]any{"rql": `text ~ "` + secretToken + `"`}
	w := do(tokenA, "POST", "/api/v1/search/work-items", rqlBody)
	if w.Code != 200 {
		t.Fatalf("rql search: %d %s", w.Code, w.Body.String())
	}
	var rqlResult struct {
		Total int `json:"total"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &rqlResult); err != nil {
		t.Fatal(err)
	}
	if rqlResult.Total != 0 {
		t.Fatalf("strict tenant read another organization's work items: %d", rqlResult.Total)
	}
	if export := do(tokenA, "POST", "/api/v1/search/work-items/export", rqlBody); export.Code != 200 || strings.Contains(export.Body.String(), secretToken) {
		t.Fatalf("rql export leaked: %d %s", export.Code, export.Body.String())
	}
	adminRQL := do(h.Token, "POST", "/api/v1/search/work-items", rqlBody)
	if adminRQL.Code != 200 || !strings.Contains(adminRQL.Body.String(), itemB) {
		t.Fatalf("admin rql search lost visibility: %d %s", adminRQL.Code, adminRQL.Body.String())
	}

	// 5. The portfolio risk aggregation never includes another tenant's project.
	risk := do(tokenA, "GET", "/api/v1/ai-governance/portfolio-risks?days=30&limit=100", nil)
	if risk.Code != 200 {
		t.Fatalf("portfolio risks: %d %s", risk.Code, risk.Body.String())
	}
	if strings.Contains(risk.Body.String(), projectB) {
		t.Fatalf("portfolio risks leaked another organization's project: %s", risk.Body.String())
	}
	if adminRisk := do(h.Token, "GET", "/api/v1/ai-governance/portfolio-risks?days=30&limit=100", nil); adminRisk.Code != 200 || !strings.Contains(adminRisk.Body.String(), projectB) {
		t.Fatalf("admin portfolio risks lost visibility: %d %s", adminRisk.Code, adminRisk.Body.String())
	}

	// 6. An account without an organization is fail-closed under strict mode:
	// its own unattributed project is invisible on the AI paths too.
	expect(orglessToken, "POST", "/api/v1/search/nl-query", map[string]any{"project_id": projectNull, "query": "high"}, 404, "org-less nl-query")
	expect(orglessToken, "GET", "/api/v1/projects/"+projectNull+"/ai-features", nil, 404, "org-less ai-features")
	// The platform administrator is never filtered.
	expect(h.Token, "POST", "/api/v1/search/nl-query", map[string]any{"project_id": projectNull, "query": "high"}, 200, "admin nl-query")
	_, _ = userA, userB
}
