package api

import (
	"context"
	"encoding/json"
	"net/http"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// TestOrgIsolationPG proves the organization surface and the row-level
// isolation it switches on: strict mode hides another organization's projects
// from lists and metrics, portfolio_logical (the default) does not, and the
// platform administrator always sees everything.
func TestOrgIsolationPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	adminHeaders := waveDBearer(h.Token)
	_, memberToken := waveDUser(t, h, "org-member-"+suffix, "member")

	// Organization creation is administrator-only and audited.
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-a-" + suffix, "name": "甲组织"}, waveDBearer(memberToken)); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin create: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-a-" + suffix}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("missing name: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-a-" + suffix, "name": "甲组织", "isolation_mode": "bogus"}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("bad isolation mode: %d %s", w.Code, w.Body.String())
	}
	w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-a-" + suffix, "name": "甲组织"}, adminHeaders)
	if w.Code != http.StatusCreated {
		t.Fatalf("create org A: %d %s", w.Code, w.Body.String())
	}
	orgA := waveDJSON(t, w)
	orgAID := orgA["id"].(string)
	if orgA["isolation_mode"] != store.IsolationPortfolioLogical {
		t.Fatalf("default isolation mode: %v", orgA["isolation_mode"])
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-a-" + suffix, "name": "重复"}, adminHeaders); w.Code != http.StatusConflict {
		t.Fatalf("duplicate slug: %d %s", w.Code, w.Body.String())
	}
	w = waveDDo(h, "POST", "/api/v1/enterprise/organizations", map[string]any{"slug": "org-b-" + suffix, "name": "乙组织"}, adminHeaders)
	if w.Code != http.StatusCreated {
		t.Fatalf("create org B: %d %s", w.Code, w.Body.String())
	}
	orgBID := waveDJSON(t, w)["id"].(string)

	if w := waveDDo(h, "GET", "/api/v1/enterprise/organizations", nil, waveDBearer(memberToken)); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin list: %d", w.Code)
	}
	list := waveDDo(h, "GET", "/api/v1/enterprise/organizations", nil, adminHeaders)
	if list.Code != http.StatusOK {
		t.Fatalf("list organizations: %d %s", list.Code, list.Body.String())
	}

	// Portfolio binding.
	var portfolioID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO portfolios (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text`,
		"组合 "+suffix, "PF"+suffix[:5]).Scan(&portfolioID); err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations/"+orgAID+"/portfolios/"+portfolioID, nil, adminHeaders); w.Code != http.StatusOK {
		t.Fatalf("bind portfolio: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations/"+orgAID+"/portfolios/11111111-1111-4111-8111-111111111111", nil, adminHeaders); w.Code != http.StatusNotFound {
		t.Fatalf("bind missing portfolio: %d %s", w.Code, w.Body.String())
	}

	// Isolation switch validation and the strict transition.
	if w := waveDDo(h, "PUT", "/api/v1/enterprise/organizations/"+orgAID+"/isolation", map[string]any{"isolation_mode": "bogus"}, adminHeaders); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("bad isolation switch: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "PUT", "/api/v1/enterprise/organizations/11111111-1111-4111-8111-111111111111/isolation", map[string]any{"isolation_mode": "strict"}, adminHeaders); w.Code != http.StatusNotFound {
		t.Fatalf("missing organization: %d %s", w.Code, w.Body.String())
	}
	w = waveDDo(h, "PUT", "/api/v1/enterprise/organizations/"+orgAID+"/isolation", map[string]any{"isolation_mode": "strict"}, adminHeaders)
	if w.Code != http.StatusOK || waveDJSON(t, w)["isolation_mode"] != store.IsolationStrict {
		t.Fatalf("strict switch: %d %s", w.Code, w.Body.String())
	}

	// Two organizations, two projects, one user who belongs to both projects so
	// only the organization filter can hide the other tenant.
	userA, tokenA := waveDUser(t, h, "iso-a-"+suffix, "member")
	userB, tokenB := waveDUser(t, h, "iso-b-"+suffix, "member")
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid`, userA, orgAID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid`, userB, orgBID); err != nil {
		t.Fatal(err)
	}
	projectA := h.ProjectID
	if _, err := h.Pool.Exec(ctx, `UPDATE projects SET organization_id=$2::uuid WHERE id=$1::uuid`, projectA, orgAID); err != nil {
		t.Fatal(err)
	}
	var projectB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO projects (id, name, key, status, owner_id, organization_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid, $4::uuid) RETURNING id::text`,
		"乙项目 "+suffix, "OB"+suffix[:5], userB, orgBID).Scan(&projectB); err != nil {
		t.Fatal(err)
	}
	var itemB string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO work_items (id, title, description, type, status, priority, clarification_questions, project_id, reporter_id) VALUES (gen_random_uuid(), $1, 'x', 'task', 'needs_triage', 'medium', '[]'::json, $2::uuid, $3::uuid) RETURNING id::text`,
		"乙事项 "+suffix, projectB, userB).Scan(&itemB); err != nil {
		t.Fatal(err)
	}
	// userA belongs to both projects: without isolation it would see itemB.
	for _, projectID := range []string{projectA, projectB} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, projectID, userA); err != nil {
			t.Fatal(err)
		}
	}

	workItemIDs := func(token string) map[string]bool {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/work-items/?limit=200", nil, waveDBearer(token))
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
	if seen := workItemIDs(tokenA); seen[itemB] {
		t.Fatalf("strict organization leaked another tenant's work item: %v", seen)
	} else if !seen[h.ItemID] {
		t.Fatalf("strict organization hid the caller's own work item: %v", seen)
	}
	if seen := workItemIDs(tokenB); !seen[itemB] {
		t.Fatalf("tenant B cannot see its own item: %v", seen)
	}
	// The platform administrator is never filtered.
	if seen := workItemIDs(h.Token); !seen[itemB] {
		t.Fatalf("admin lost visibility: %v", seen)
	}

	// Metrics are refused across the organization boundary and allowed inside it.
	principalA := authz.Principal{UserID: userA}
	if _, err := h.Server.store.MetricWIP(ctx, principalA, projectA); err != nil {
		t.Fatalf("own project metric: %v", err)
	}
	if _, err := h.Server.store.MetricWIP(ctx, principalA, projectB); err == nil {
		t.Fatal("cross-organization metric must be refused in strict mode")
	}
	if scope, err := h.Server.store.OrgScope(ctx, principalA); err != nil || scope != orgAID {
		t.Fatalf("OrgScope: %q %v", scope, err)
	}

	// Switching back to portfolio_logical removes the row filter again.
	w = waveDDo(h, "PUT", "/api/v1/enterprise/organizations/"+orgAID+"/isolation", map[string]any{"isolation_mode": "portfolio_logical"}, adminHeaders)
	if w.Code != http.StatusOK {
		t.Fatalf("relax isolation: %d %s", w.Code, w.Body.String())
	}
	if seen := workItemIDs(tokenA); !seen[itemB] {
		t.Fatalf("portfolio_logical still filtered: %v", seen)
	}
	if _, err := h.Server.store.MetricWIP(ctx, principalA, projectB); err != nil {
		t.Fatalf("metric after relaxing isolation: %v", err)
	}
	if scope, err := h.Server.store.OrgScope(ctx, principalA); err != nil || scope != "" {
		t.Fatalf("OrgScope after relax: %q %v", scope, err)
	}

	// Audit rows cover creation, portfolio binding and both isolation switches.
	audit := waveDDo(h, "GET", "/api/v1/audit-logs/?action=organization.create&limit=50", nil, adminHeaders)
	if audit.Code != http.StatusOK {
		t.Fatalf("audit list: %d %s", audit.Code, audit.Body.String())
	}
	var created []auditLogResponse
	if err := json.Unmarshal(audit.Body.Bytes(), &created); err != nil {
		t.Fatal(err)
	}
	matched := 0
	for _, row := range created {
		if row.EntityID != nil && *row.EntityID == orgAID && row.Changes != nil {
			matched++
		}
	}
	if matched != 1 {
		t.Fatalf("organization.create audit rows for org A: %d", matched)
	}
	iso := waveDDo(h, "GET", "/api/v1/audit-logs/?action=organization.isolation_update&limit=50", nil, adminHeaders)
	var switched []auditLogResponse
	if err := json.Unmarshal(iso.Body.Bytes(), &switched); err != nil {
		t.Fatal(err)
	}
	if len(switched) != 2 {
		t.Fatalf("isolation audit rows: %d %s", len(switched), iso.Body.String())
	}
	bind := waveDDo(h, "GET", "/api/v1/audit-logs/?action=organization.bind_portfolio&limit=50", nil, adminHeaders)
	var bound []auditLogResponse
	if err := json.Unmarshal(bind.Body.Bytes(), &bound); err != nil {
		t.Fatal(err)
	}
	if len(bound) != 1 || bound[0].EntityID == nil || *bound[0].EntityID != orgAID {
		t.Fatalf("bind audit rows: %v", bound)
	}
}

// TestOrgIsolationMissingOrganizationFailClosedPG pins the strict-mode semantics
// for accounts without an organization: as soon as any organization enforces
// strict isolation, a non-admin without an organization sees no rows (fail
// closed) instead of bypassing the filter. It also proves portfolio binding does
// not silently backfill project organizations (no unauthorized migration).
func TestOrgIsolationMissingOrganizationFailClosedPG(t *testing.T) {
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET role='admin' WHERE id=$1::uuid`, h.UserID); err != nil {
		t.Fatal(err)
	}
	adminHeaders := waveDBearer(h.Token)
	var orgA string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO organizations (id, slug, name, isolation_mode) VALUES (gen_random_uuid(), $1, '严格组织', 'strict') RETURNING id::text`,
		"strict-org-"+suffix).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	userA, tokenA := waveDUser(t, h, "strict-a-"+suffix, "member")
	if _, err := h.Pool.Exec(ctx, `UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid`, userA, orgA); err != nil {
		t.Fatal(err)
	}
	// An org-less member and a project with no organization, both fully joined.
	orgless, orglessToken := waveDUser(t, h, "orgless-"+suffix, "member")
	var projectA, projectNull string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO projects (id, name, key, status, owner_id, organization_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid, $4::uuid) RETURNING id::text`,
		"甲项目 "+suffix, "PA"+suffix[:5], userA, orgA).Scan(&projectA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO projects (id, name, key, status, owner_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text`,
		"无组织项目 "+suffix, "PN"+suffix[:5], orgless).Scan(&projectNull); err != nil {
		t.Fatal(err)
	}
	var itemA, itemNull string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO work_items (id, title, description, type, status, priority, clarification_questions, project_id, reporter_id) VALUES (gen_random_uuid(), $1, 'x', 'task', 'needs_triage', 'medium', '[]'::json, $2::uuid, $3::uuid) RETURNING id::text`,
		"甲事项 "+suffix, projectA, userA).Scan(&itemA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO work_items (id, title, description, type, status, priority, clarification_questions, project_id, reporter_id) VALUES (gen_random_uuid(), $1, 'x', 'task', 'needs_triage', 'medium', '[]'::json, $2::uuid, $3::uuid) RETURNING id::text`,
		"无组织事项 "+suffix, projectNull, orgless).Scan(&itemNull); err != nil {
		t.Fatal(err)
	}
	for _, pair := range [][2]string{{projectA, userA}, {projectA, orgless}, {projectNull, orgless}} {
		if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, pair[0], pair[1]); err != nil {
			t.Fatal(err)
		}
	}
	workItemIDs := func(token string) map[string]bool {
		t.Helper()
		w := waveDDo(h, "GET", "/api/v1/work-items/?limit=200", nil, waveDBearer(token))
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
	// The strict organization member sees only its own tenant.
	if seen := workItemIDs(tokenA); !seen[itemA] || seen[itemNull] {
		t.Fatalf("strict member visibility: %v", seen)
	}
	// The org-less member is fail-closed: no rows at all, even though it is a
	// member of both projects and owns one of them.
	if seen := workItemIDs(orglessToken); len(seen) != 0 {
		t.Fatalf("org-less member bypassed strict isolation: %v", seen)
	}
	orglessPrincipal := authz.Principal{UserID: orgless}
	if scope, err := h.Server.store.OrgScope(ctx, orglessPrincipal); err != nil || scope != authz.NoOrganizationScope {
		t.Fatalf("org-less OrgScope: %q %v", scope, err)
	}
	if _, err := h.Server.store.MetricWIP(ctx, orglessPrincipal, projectNull); err == nil {
		t.Fatal("org-less metric must fail closed in strict mode")
	}
	if _, err := h.Server.store.ProjectCRUDGet(ctx, orglessPrincipal, projectNull, authz.ActionView); err == nil {
		t.Fatal("org-less project read must fail closed in strict mode")
	}
	if _, err := h.Server.store.RequirementTraceabilityScoped(ctx, projectNull, orglessPrincipal); err == nil {
		t.Fatal("org-less traceability must fail closed in strict mode")
	}
	// The platform administrator is never filtered.
	if seen := workItemIDs(h.Token); !seen[itemA] || !seen[itemNull] {
		t.Fatalf("admin visibility: %v", seen)
	}

	// Portfolio binding must not backfill projects: the bound project keeps a
	// NULL organization and therefore stays invisible to the strict tenant.
	var portfolioID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO portfolios (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text`,
		"绑定组合 "+suffix, "PB"+suffix[:5]).Scan(&portfolioID); err != nil {
		t.Fatal(err)
	}
	var boundProject string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO projects (id, name, key, status, owner_id, portfolio_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid, $4::uuid) RETURNING id::text`,
		"组合项目 "+suffix, "PQ"+suffix[:5], userA, portfolioID).Scan(&boundProject); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, boundProject, userA); err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/organizations/"+orgA+"/portfolios/"+portfolioID, nil, adminHeaders); w.Code != http.StatusOK {
		t.Fatalf("bind portfolio: %d %s", w.Code, w.Body.String())
	}
	var boundOrg *string
	if err := h.Pool.QueryRow(ctx, `SELECT organization_id::text FROM projects WHERE id=$1::uuid`, boundProject).Scan(&boundOrg); err != nil {
		t.Fatal(err)
	}
	if boundOrg != nil {
		t.Fatalf("portfolio binding migrated the project organization: %q", *boundOrg)
	}
	if _, err := h.Server.store.ProjectCRUDGet(ctx, authz.Principal{UserID: userA}, boundProject, authz.ActionView); err == nil {
		t.Fatal("strict tenant saw a project without an organization")
	}
}
