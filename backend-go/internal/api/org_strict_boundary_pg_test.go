package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// TestStrictOrganizationIsolationFromRelaxedTenantPG pins B1: once any
// organization enforces strict isolation, a member of a portfolio_logical
// organization (and an account without an organization) must not reach the
// strict tenant's rows through lists, detail, writes, RQL search or portfolio
// aggregation, even while holding a project role on the strict tenant's
// project. Same-organization access and platform administration keep working,
// and relaxing the strict tenant restores the pre-isolation behavior.
func TestStrictOrganizationIsolationFromRelaxedTenantPG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	suffix := harnessSuffix(t)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	seedOrg := func(slug, mode string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO organizations(id,slug,name,isolation_mode) VALUES(gen_random_uuid(),$1,'边界组织 '||$2,$2) RETURNING id::text`, slug, mode).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	orgStrict := seedOrg("b1-strict-"+suffix, "strict")
	orgLoose := seedOrg("b1-loose-"+suffix, "portfolio_logical")
	seedUser := func(name, org string) (string, string) {
		t.Helper()
		var id string
		var orgArg any
		if org != "" {
			orgArg = org
		}
		if err := h.Pool.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role,organization_id) VALUES(gen_random_uuid(),$1,$2,true,'member',$3::uuid) RETURNING id::text`,
			"b1-"+name+"-"+suffix, "b1-"+name+"-"+suffix+"@example.test", orgArg).Scan(&id); err != nil {
			t.Fatal(err)
		}
		token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
		if err != nil {
			t.Fatal(err)
		}
		return id, token
	}
	looseUser, looseToken := seedUser("loose", orgLoose)
	strictUser, strictToken := seedUser("strict", orgStrict)
	orglessUser, orglessToken := seedUser("orgless", "")
	seedProject := func(name, key, owner, org string) string {
		t.Helper()
		var orgArg any
		if org != "" {
			orgArg = org
		}
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id,organization_id) VALUES(gen_random_uuid(),$1,$2,'active',$3::uuid,$4::uuid) RETURNING id::text`,
			name+" "+suffix, key+suffix[:4], owner, orgArg).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	projectLoose := seedProject("宽松组织项目", "B1L", looseUser, orgLoose)
	projectStrict := seedProject("严格组织项目", "B1S", strictUser, orgStrict)
	seedItem := func(project, reporter, title string) string {
		t.Helper()
		var id string
		if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items(id,project_id,title,type,status,priority,number,reporter_id,clarification_questions) VALUES(gen_random_uuid(),$1::uuid,$2,'task','needs_triage','high',202,$3::uuid,'[]'::json) RETURNING id::text`,
			project, title, reporter).Scan(&id); err != nil {
			t.Fatal(err)
		}
		return id
	}
	secretToken := "strictsecret" + suffix
	itemLoose := seedItem(projectLoose, looseUser, "宽松组织事项 "+suffix)
	itemStrict := seedItem(projectStrict, strictUser, "严格组织秘密事项 "+secretToken)
	// The relaxed-tenant member holds the owner role on the strict tenant's
	// project, so only the organization boundary can refuse the cross-tenant
	// calls. The org-less member is joined too and must still fail closed.
	for _, pair := range [][2]string{
		{projectLoose, looseUser}, {projectStrict, looseUser},
		{projectStrict, strictUser}, {projectStrict, orglessUser}, {projectLoose, orglessUser},
	} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'owner')`, pair[0], pair[1]); err != nil {
			t.Fatal(err)
		}
	}

	// Scope resolution: relaxed tenant confined to itself, strict tenant to
	// itself, org-less fails closed, platform administrator unscoped.
	scopeOf := func(p authz.Principal) string {
		t.Helper()
		scope, err := h.Server.store.OrgScope(ctx, p)
		if err != nil {
			t.Fatal(err)
		}
		return scope
	}
	if got := scopeOf(authz.Principal{UserID: looseUser}); got != orgLoose {
		t.Fatalf("relaxed tenant scope = %q, want %q", got, orgLoose)
	}
	if got := scopeOf(authz.Principal{UserID: strictUser}); got != orgStrict {
		t.Fatalf("strict tenant scope = %q, want %q", got, orgStrict)
	}
	if got := scopeOf(authz.Principal{UserID: orglessUser}); got != authz.NoOrganizationScope {
		t.Fatalf("org-less scope = %q, want fail-closed sentinel", got)
	}
	if got := scopeOf(authz.Principal{UserID: h.UserID, IsAdmin: true}); got != "" {
		t.Fatalf("administrator scope = %q, want empty", got)
	}

	do := func(token, method, path string, body any) *httptest.ResponseRecorder {
		t.Helper()
		return customFieldsRequest(h, token, method, path, body)
	}

	// List and detail: the relaxed tenant sees its own project and never the
	// strict tenant's, and the platform administrator still sees both.
	projectsFor := func(token string) string {
		t.Helper()
		w := do(token, "GET", "/api/v1/projects/", nil)
		if w.Code != http.StatusOK {
			t.Fatalf("list projects: %d %s", w.Code, w.Body.String())
		}
		return w.Body.String()
	}
	looseList := projectsFor(looseToken)
	if !strings.Contains(looseList, projectLoose) || strings.Contains(looseList, projectStrict) {
		t.Fatalf("relaxed tenant project list leaked: %s", looseList)
	}
	if adminList := projectsFor(h.Token); !strings.Contains(adminList, projectStrict) || !strings.Contains(adminList, projectLoose) {
		t.Fatalf("administrator lost project visibility: %s", adminList)
	}
	if w := do(looseToken, "GET", "/api/v1/projects/"+projectLoose, nil); w.Code != http.StatusOK {
		t.Fatalf("own-organization project detail: %d %s", w.Code, w.Body.String())
	}
	if w := do(looseToken, "GET", "/api/v1/projects/"+projectStrict, nil); w.Code != http.StatusNotFound {
		t.Fatalf("cross-tenant project detail: %d %s", w.Code, w.Body.String())
	}
	if w := do(strictToken, "GET", "/api/v1/projects/"+projectStrict, nil); w.Code != http.StatusOK {
		t.Fatalf("strict tenant lost its own project detail: %d %s", w.Code, w.Body.String())
	}
	if w := do(strictToken, "GET", "/api/v1/projects/"+projectLoose, nil); w.Code != http.StatusNotFound {
		t.Fatalf("strict tenant read the relaxed tenant's project: %d %s", w.Code, w.Body.String())
	}

	// Work-item list: visibility follows the organization boundary.
	itemsFor := func(token string) map[string]bool {
		t.Helper()
		w := do(token, "GET", "/api/v1/work-items/?limit=200", nil)
		if w.Code != http.StatusOK {
			t.Fatalf("list work items: %d %s", w.Code, w.Body.String())
		}
		var items []workItemResponse
		if err := json.Unmarshal(w.Body.Bytes(), &items); err != nil {
			t.Fatal(err)
		}
		seen := map[string]bool{}
		for _, item := range items {
			seen[item.ID] = true
		}
		return seen
	}
	if seen := itemsFor(looseToken); !seen[itemLoose] || seen[itemStrict] {
		t.Fatalf("relaxed tenant work-item list: %v", seen)
	}
	if seen := itemsFor(strictToken); !seen[itemStrict] || seen[itemLoose] {
		t.Fatalf("strict tenant work-item list: %v", seen)
	}
	if seen := itemsFor(orglessToken); len(seen) != 0 {
		t.Fatalf("org-less member bypassed strict isolation: %v", seen)
	}
	if seen := itemsFor(h.Token); !seen[itemStrict] || !seen[itemLoose] {
		t.Fatalf("administrator lost work-item visibility: %v", seen)
	}

	// Writes: the organization boundary refuses the strict tenant's project for
	// the relaxed member (store guard and HTTP write), and allows its own.
	loosePrincipal := authz.Principal{UserID: looseUser}
	if _, err := h.Server.store.MetricWIP(ctx, loosePrincipal, projectStrict); err == nil {
		t.Fatal("relaxed tenant read a strict tenant metric")
	}
	if _, err := h.Server.store.MetricWIP(ctx, loosePrincipal, projectLoose); err != nil {
		t.Fatalf("own-organization metric: %v", err)
	}
	if _, err := h.Server.store.SetAnomalyThresholds(ctx, loosePrincipal, projectStrict, store.AnomalyThresholds{}); err == nil {
		t.Fatal("relaxed tenant wrote to a strict tenant project")
	}
	thresholdBody := map[string]any{"thresholds": map[string]any{"cycle_time_spike": map[string]any{"sigma": 4.5}}}
	if w := do(looseToken, "PUT", "/api/v1/metrics/projects/"+projectStrict+"/anomaly-thresholds", thresholdBody); w.Code != http.StatusNotFound {
		t.Fatalf("cross-tenant threshold write: %d %s", w.Code, w.Body.String())
	}
	if w := do(looseToken, "PUT", "/api/v1/metrics/projects/"+projectLoose+"/anomaly-thresholds", thresholdBody); w.Code != http.StatusOK {
		t.Fatalf("own-organization threshold write: %d %s", w.Code, w.Body.String())
	}
	if err := h.Server.store.EnsureProjectOrgAccess(ctx, loosePrincipal, projectStrict); err == nil {
		t.Fatal("relaxed tenant passed the strict project org guard")
	}

	// RQL search and export: the strict tenant's work item is not searchable.
	rqlBody := map[string]any{"rql": `text ~ "` + secretToken + `"`}
	w := do(looseToken, "POST", "/api/v1/search/work-items", rqlBody)
	if w.Code != http.StatusOK {
		t.Fatalf("rql search: %d %s", w.Code, w.Body.String())
	}
	var rqlResult struct {
		Total int `json:"total"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &rqlResult); err != nil {
		t.Fatal(err)
	}
	if rqlResult.Total != 0 {
		t.Fatalf("relaxed tenant searched a strict tenant work item: %d", rqlResult.Total)
	}
	if export := do(looseToken, "POST", "/api/v1/search/work-items/export", rqlBody); export.Code != http.StatusOK || strings.Contains(export.Body.String(), secretToken) {
		t.Fatalf("relaxed tenant export leaked: %d %s", export.Code, export.Body.String())
	}
	if adminSearch := do(h.Token, "POST", "/api/v1/search/work-items", rqlBody); adminSearch.Code != http.StatusOK || !strings.Contains(adminSearch.Body.String(), itemStrict) {
		t.Fatalf("administrator search lost the strict tenant row: %d %s", adminSearch.Code, adminSearch.Body.String())
	}

	// Portfolio aggregation: the strict tenant's project never enters the
	// relaxed member's summary.
	report, err := h.Server.store.BuildPortfolioRisksReport(ctx, loosePrincipal, 30, 50)
	if err != nil {
		t.Fatal(err)
	}
	sawLoose, sawStrict := false, false
	for _, project := range report.Projects {
		if project.ProjectID == projectLoose {
			sawLoose = true
		}
		if project.ProjectID == projectStrict {
			sawStrict = true
		}
	}
	if !sawLoose || sawStrict {
		t.Fatalf("portfolio summary crossed the boundary: loose=%v strict=%v", sawLoose, sawStrict)
	}

	// Relaxing the strict tenant restores the pre-isolation behavior: no
	// organization is strict any more, so the relaxed member sees both again.
	if _, err := h.Pool.Exec(ctx, `UPDATE organizations SET isolation_mode='portfolio_logical' WHERE id=$1::uuid`, orgStrict); err != nil {
		t.Fatal(err)
	}
	if got := scopeOf(authz.Principal{UserID: looseUser}); got != "" {
		t.Fatalf("scope after relaxing the last strict tenant = %q, want empty", got)
	}
	if w := do(looseToken, "GET", "/api/v1/projects/"+projectStrict, nil); w.Code != http.StatusOK {
		t.Fatalf("relaxed tenant lost the project after isolation was lifted: %d %s", w.Code, w.Body.String())
	}
	if seen := itemsFor(looseToken); !seen[itemStrict] {
		t.Fatalf("relaxed tenant lost the work item after isolation was lifted: %v", seen)
	}
}
