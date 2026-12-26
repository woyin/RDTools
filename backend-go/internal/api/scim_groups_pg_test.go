package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"sync"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
)

// newSCIMGroupHarness layers the administrator mapping routes over the shared
// SCIM harness so tests exercise the real Handler for both surfaces.
func newSCIMGroupHarness(t *testing.T, configure func(*config.Config)) *aiHarness {
	t.Helper()
	h := newWaveDHarness(t, configure)
	base := h.Handler
	mux := http.NewServeMux()
	h.Server.RegisterSCIMGroupMappingRoutes(mux)
	mux.Handle("/", base)
	h.Handler = mux
	return h
}

// TestSCIMGroupsLifecyclePG proves the organization-scoped SCIM Groups surface
// end to end: only provable groups are exposed, member adds are cross-org safe
// and idempotent, and removal never damages a manual grant.
func TestSCIMGroupsLifecyclePG(t *testing.T) {
	suffix := harnessSuffix(t)
	h := newSCIMGroupHarness(t, nil)
	ctx := context.Background()

	mustQuery := func(sql string, args []any, dest ...any) {
		t.Helper()
		if err := h.Pool.QueryRow(ctx, sql, args...).Scan(dest...); err != nil {
			t.Fatalf("seed %q: %v", sql, err)
		}
	}
	mustExec := func(sql string, args ...any) {
		t.Helper()
		if _, err := h.Pool.Exec(ctx, sql, args...); err != nil {
			t.Fatalf("exec %q: %v", sql, err)
		}
	}

	var orgA, orgB string
	mustQuery("INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 甲', 'portfolio_logical', true) RETURNING id::text", []any{"sg-org-a-" + suffix}, &orgA)
	mustQuery("INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 乙', 'portfolio_logical', true) RETURNING id::text", []any{"sg-org-b-" + suffix}, &orgB)

	var portfolioA, portfolioB, portfolioShared string
	mustQuery("INSERT INTO portfolios (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text", []any{"组合甲", "PGA" + suffix}, &portfolioA)
	mustQuery("INSERT INTO portfolios (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text", []any{"组合乙", "PGB" + suffix}, &portfolioB)
	mustQuery("INSERT INTO portfolios (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text", []any{"共享组合", "PGS" + suffix}, &portfolioShared)
	mustExec("INSERT INTO organization_portfolios (organization_id, portfolio_id) VALUES ($1::uuid, $2::uuid)", orgA, portfolioA)
	mustExec("INSERT INTO organization_portfolios (organization_id, portfolio_id) VALUES ($1::uuid, $2::uuid)", orgB, portfolioB)
	mustExec("INSERT INTO organization_portfolios (organization_id, portfolio_id) VALUES ($1::uuid, $2::uuid)", orgA, portfolioShared)
	mustExec("INSERT INTO organization_portfolios (organization_id, portfolio_id) VALUES ($1::uuid, $2::uuid)", orgB, portfolioShared)

	var teamA, teamB, teamUnowned, teamAmbiguous string
	mustQuery("INSERT INTO teams (id, name, key, status, portfolio_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text", []any{"组甲-" + suffix, "GRPA" + suffix, portfolioA}, &teamA)
	mustQuery("INSERT INTO teams (id, name, key, status, portfolio_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text", []any{"组乙-" + suffix, "GRPB" + suffix, portfolioB}, &teamB)
	mustQuery("INSERT INTO teams (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text", []any{"无主组-" + suffix, "GRPU" + suffix}, &teamUnowned)
	mustQuery("INSERT INTO teams (id, name, key, status, portfolio_id) VALUES (gen_random_uuid(), $1, $2, 'active', $3::uuid) RETURNING id::text", []any{"共享组-" + suffix, "GRPS" + suffix, portfolioShared}, &teamAmbiguous)

	var userA, userB, userInactive, userManual, userNoOrg string
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg-ua-" + suffix, "sg-ua-" + suffix + "@example.test", orgA}, &userA)
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg-ub-" + suffix, "sg-ub-" + suffix + "@example.test", orgB}, &userB)
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, false, 'member', $3::uuid) RETURNING id::text", []any{"sg-ui-" + suffix, "sg-ui-" + suffix + "@example.test", orgA}, &userInactive)
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg-um-" + suffix, "sg-um-" + suffix + "@example.test", orgA}, &userManual)
	mustQuery("INSERT INTO users (id, username, email, is_active, role) VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text", []any{"sg-un-" + suffix, "sg-un-" + suffix + "@example.test"}, &userNoOrg)

	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgA}
	headers := waveDBearer(waveDSCIMToken)

	// Scoped list exposes only teamA; teamB, unowned and ambiguous teams stay hidden.
	list := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Groups", nil, headers))
	if list["totalResults"].(float64) != 1 {
		t.Fatalf("scoped group list: %v", list)
	}
	resources := list["Resources"].([]any)
	group := resources[0].(map[string]any)
	if group["id"] != teamA || group["externalId"] != "GRPA"+suffix || group["displayName"] != "组甲-"+suffix {
		t.Fatalf("group resource: %v", group)
	}
	if meta, ok := group["meta"].(map[string]any); !ok || meta["resourceType"] != "Group" {
		t.Fatalf("group meta: %v", group["meta"])
	}

	// Filters: externalId (team key) and displayName equality; unsupported filter is 400.
	if got := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Groups?filter="+url.QueryEscape("externalId eq GRPA"+suffix), nil, headers)); got["totalResults"].(float64) != 1 {
		t.Fatalf("externalId filter: %v", got)
	}
	if got := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Groups?filter="+url.QueryEscape("displayName eq 组甲-"+suffix), nil, headers)); got["totalResults"].(float64) != 1 {
		t.Fatalf("displayName filter: %v", got)
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups?filter="+url.QueryEscape("members eq x"), nil, headers); w.Code != http.StatusBadRequest {
		t.Fatalf("unsupported group filter: %d %s", w.Code, w.Body.String())
	}

	// Cross-organization, unowned and ambiguous teams are not readable.
	for name, id := range map[string]string{"teamB": teamB, "unowned": teamUnowned, "ambiguous": teamAmbiguous, "malformed": "not-a-uuid"} {
		if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups/"+id, nil, headers); w.Code != http.StatusNotFound {
			t.Fatalf("hidden group %s: %d %s", name, w.Code, w.Body.String())
		}
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups/"+teamA, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("get teamA: %d %s", w.Code, w.Body.String())
	}

	patch := func(id string, ops ...map[string]any) *httptest.ResponseRecorder {
		return waveDDo(h, "PATCH", "/api/v1/scim/v2/Groups/"+id, map[string]any{
			"schemas":    []string{"urn:ietf:params:scim:api:messages:2.0:PatchOp"},
			"Operations": ops,
		}, headers)
	}

	// Cross-organization member add is refused and writes nothing.
	if w := patch(teamA, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userB}}}); w.Code != http.StatusConflict {
		t.Fatalf("cross-org add: %d %s", w.Code, w.Body.String())
	}
	// Inactive member is refused.
	if w := patch(teamA, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userInactive}}}); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("inactive add: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid", teamA); n != 0 {
		t.Fatalf("members after refused adds: %d", n)
	}

	// Add an in-organization member, then repeat: idempotent, no duplicate row/log.
	if w := patch(teamA, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("add member: %d %s", w.Code, w.Body.String())
	}
	if w := patch(teamA, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("repeat add: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", teamA, userA); n != 1 {
		t.Fatalf("member rows after repeat add: %d", n)
	}
	if n := h.count(t, "scim_sync_logs", "operation='group.member.add' AND status='succeeded' AND external_id=$1 AND username=$2", teamA, userA); n != 1 {
		t.Fatalf("add sync logs after repeat: %d", n)
	}
	var role, provBy string
	if err := h.Pool.QueryRow(ctx, "SELECT role, provisioned_by FROM team_members WHERE team_id=$1::uuid AND user_id=$2::uuid", teamA, userA).Scan(&role, &provBy); err != nil || role != "member" || provBy != "scim" {
		t.Fatalf("scim member role=%s source=%s err=%v", role, provBy, err)
	}

	// A manual grant (default provisioned_by) must survive a SCIM removal request.
	mustExec("INSERT INTO team_members (id, team_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'lead')", teamA, userManual)
	if w := patch(teamA, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userManual}}}); w.Code != http.StatusConflict {
		t.Fatalf("manual member removal: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", teamA, userManual); n != 1 {
		t.Fatalf("manual member was removed: %d", n)
	}

	// A SCIM-added member whose role was manually escalated must also survive.
	mustExec("UPDATE team_members SET role='lead', updated_at=now() WHERE team_id=$1::uuid AND user_id=$2::uuid", teamA, userA)
	if w := patch(teamA, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusConflict {
		t.Fatalf("escalated member removal: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", teamA, userA); n != 1 {
		t.Fatalf("escalated member was removed: %d", n)
	}
	mustExec("UPDATE team_members SET role='member' WHERE team_id=$1::uuid AND user_id=$2::uuid", teamA, userA)
	if w := patch(teamA, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("remove scim member: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", teamA, userA); n != 0 {
		t.Fatalf("scim member not removed: %d", n)
	}
	if w := patch(teamA, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("idempotent remove: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", teamA, userManual); n != 1 {
		t.Fatalf("manual member lost: %d", n)
	}

	// displayName sync renames the mapped team; replacing the whole member list is refused.
	if w := patch(teamA, map[string]any{"op": "replace", "path": "displayName", "value": "组甲改名-" + suffix}); w.Code != http.StatusOK {
		t.Fatalf("rename: %d %s", w.Code, w.Body.String())
	}
	var teamName string
	if err := h.Pool.QueryRow(ctx, "SELECT name FROM teams WHERE id=$1::uuid", teamA).Scan(&teamName); err != nil || teamName != "组甲改名-"+suffix {
		t.Fatalf("team name after rename=%s err=%v", teamName, err)
	}
	if w := patch(teamA, map[string]any{"op": "replace", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusBadRequest {
		t.Fatalf("replace members: %d %s", w.Code, w.Body.String())
	}

	// A legacy manual team (no SCIM mapping) must never be deleted.
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Groups/"+teamA, nil, headers); w.Code != http.StatusConflict {
		t.Fatalf("delete manual team: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "teams", "id=$1::uuid", teamA); n != 1 {
		t.Fatalf("manual team was deleted")
	}

	// Real group creation: explicit organization mapping + team + members.
	createBody := map[string]any{
		"externalId":  "idp-grp-" + suffix,
		"displayName": "IdP 组-" + suffix,
		"members":     []map[string]any{{"value": userA}},
	}
	w := waveDDo(h, "POST", "/api/v1/scim/v2/Groups", createBody, headers)
	if w.Code != http.StatusCreated {
		t.Fatalf("create group: %d %s", w.Code, w.Body.String())
	}
	created := waveDJSON(t, w)
	createdID := created["id"].(string)
	if created["externalId"] != "idp-grp-"+suffix || created["displayName"] != "IdP 组-"+suffix {
		t.Fatalf("created group body: %v", created)
	}
	if n := h.count(t, "scim_group_mappings", "team_id=$1::uuid AND organization_id=$2::uuid AND provisioned_by='scim' AND external_id=$3", createdID, orgA, "idp-grp-"+suffix); n != 1 {
		t.Fatalf("mapping rows after create: %d", n)
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid AND provisioned_by='scim'", createdID, userA); n != 1 {
		t.Fatalf("created group member: %d", n)
	}
	// Duplicate delivery of the same externalId is idempotent (same group id).
	w = waveDDo(h, "POST", "/api/v1/scim/v2/Groups", createBody, headers)
	if w.Code != http.StatusOK || waveDJSON(t, w)["id"] != createdID {
		t.Fatalf("duplicate create: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "teams", "name=$1", "IdP 组-"+suffix); n != 1 {
		t.Fatalf("duplicate create made extra teams: %d", n)
	}
	// Update: add a second member then remove the first.
	if w := patch(createdID, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userManual}}}); w.Code != http.StatusOK {
		t.Fatalf("add to created group: %d %s", w.Code, w.Body.String())
	}
	if w := patch(createdID, map[string]any{"op": "replace", "path": "displayName", "value": "IdP 组改名-" + suffix}); w.Code != http.StatusOK {
		t.Fatalf("rename created group: %d %s", w.Code, w.Body.String())
	}
	var mappingDisplay string
	if err := h.Pool.QueryRow(ctx, "SELECT display_name FROM scim_group_mappings WHERE team_id=$1::uuid", createdID).Scan(&mappingDisplay); err != nil || mappingDisplay != "IdP 组改名-"+suffix {
		t.Fatalf("mapping display_name=%s err=%v", mappingDisplay, err)
	}
	// SCIM-added members are removable, but a manually inserted member blocks deletion.
	if w := patch(createdID, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userManual}}}); w.Code != http.StatusOK {
		t.Fatalf("remove second member: %d %s", w.Code, w.Body.String())
	}
	mustExec("INSERT INTO team_members (id, team_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')", createdID, userManual)
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Groups/"+createdID, nil, headers); w.Code != http.StatusConflict {
		t.Fatalf("delete group with manual member: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "teams", "id=$1::uuid", createdID); n != 1 {
		t.Fatalf("group with manual member was deleted")
	}
	if w := patch(createdID, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("remove from created group: %d %s", w.Code, w.Body.String())
	}
	mustExec("DELETE FROM team_members WHERE team_id=$1::uuid AND provisioned_by='manual'", createdID)
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Groups/"+createdID, nil, headers); w.Code != http.StatusNoContent {
		t.Fatalf("delete scim group: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "teams", "id=$1::uuid", createdID); n != 0 {
		t.Fatalf("scim team survived delete")
	}
	if n := h.count(t, "scim_group_mappings", "team_id=$1::uuid", createdID); n != 0 {
		t.Fatalf("mapping survived delete")
	}

	// Unscoped token: no group creation, and it only sees unmapped legacy teams.
	h.Server.cfg.SCIM.OrganizationID = ""
	if w := waveDDo(h, "POST", "/api/v1/scim/v2/Groups", map[string]any{"displayName": "x", "externalId": "x" + suffix}, headers); w.Code != http.StatusForbidden {
		t.Fatalf("unscoped create: %d %s", w.Code, w.Body.String())
	}
	unscoped := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Groups", nil, headers))
	seen := map[string]bool{}
	for _, item := range unscoped["Resources"].([]any) {
		seen[item.(map[string]any)["id"].(string)] = true
	}
	if seen[teamAmbiguous] {
		t.Fatalf("ambiguous team leaked to unscoped token: %v", seen)
	}
	if !seen[teamUnowned] || !seen[teamA] {
		t.Fatalf("unscoped list missing expected teams: %v", seen)
	}
	if w := patch(teamA, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusConflict {
		t.Fatalf("unscoped write to owned team: %d %s", w.Code, w.Body.String())
	}
	if w := patch(teamUnowned, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusConflict {
		t.Fatalf("unscoped add org user to unowned team: %d %s", w.Code, w.Body.String())
	}
	if w := patch(teamUnowned, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userNoOrg}}}); w.Code != http.StatusOK {
		t.Fatalf("unscoped add unowned user: %d %s", w.Code, w.Body.String())
	}

	// Audit trail records service-actor group membership changes.
	if n := h.count(t, "audit_logs", "action='scim.group.member.add' AND entity_id=$1 AND actor_type='service'", teamA); n == 0 {
		t.Fatalf("missing group member add audit")
	}
	if n := h.count(t, "audit_logs", "action='scim.group.rename' AND entity_id=$1 AND actor_type='service'", teamA); n == 0 {
		t.Fatalf("missing group rename audit")
	}

	// Unauthenticated and wrong-token group access is 401.
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups", nil, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("no token groups: %d", w.Code)
	}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Groups/"+teamA, map[string]any{"Operations": []map[string]any{{"op": "replace", "path": "displayName", "value": "x"}}}, waveDBearer("wrong-token")); w.Code != http.StatusUnauthorized {
		t.Fatalf("wrong token patch: %d", w.Code)
	}
}

// TestSCIMGroupAdminMappingAndMultiSourcePG covers administrator-only mapping
// endpoints, cross-organization authorization and multi-source revocation.
func TestSCIMGroupAdminMappingAndMultiSourcePG(t *testing.T) {
	suffix := harnessSuffix(t)
	h := newSCIMGroupHarness(t, nil)
	ctx := context.Background()
	mustQuery := func(sql string, args []any, dest ...any) {
		t.Helper()
		if err := h.Pool.QueryRow(ctx, sql, args...).Scan(dest...); err != nil {
			t.Fatalf("seed %q: %v", sql, err)
		}
	}
	var orgA, orgB string
	mustQuery("INSERT INTO organizations (id, slug, name, isolation_mode) VALUES (gen_random_uuid(), $1, '甲', 'portfolio_logical') RETURNING id::text", []any{"sg2-org-a-" + suffix}, &orgA)
	mustQuery("INSERT INTO organizations (id, slug, name, isolation_mode) VALUES (gen_random_uuid(), $1, '乙', 'portfolio_logical') RETURNING id::text", []any{"sg2-org-b-" + suffix}, &orgB)
	var teamManual string
	mustQuery("INSERT INTO teams (id, name, key, status) VALUES (gen_random_uuid(), $1, $2, 'active') RETURNING id::text", []any{"人工团队-" + suffix, "MT" + suffix}, &teamManual)
	var userA, userB string
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg2-ua-" + suffix, "sg2-ua-" + suffix + "@example.test", orgA}, &userA)
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg2-ub-" + suffix, "sg2-ub-" + suffix + "@example.test", orgB}, &userB)

	adminID, adminToken := waveDUser(t, h, "sg2-admin-"+suffix, "admin")
	_, memberToken := waveDUser(t, h, "sg2-member-"+suffix, "member")
	adminHeaders := waveDBearer(adminToken)

	// Admin-only: anonymous and non-admin are rejected.
	if w := waveDDo(h, "GET", "/api/v1/enterprise/scim/group-mappings", nil, nil); w.Code != http.StatusUnauthorized {
		t.Fatalf("anonymous mapping list: %d", w.Code)
	}
	if w := waveDDo(h, "POST", "/api/v1/enterprise/scim/group-mappings", map[string]any{}, waveDBearer(memberToken)); w.Code != http.StatusForbidden {
		t.Fatalf("non-admin mapping create: %d", w.Code)
	}
	// Map the manual team to orgB explicitly.
	w := waveDDo(h, "POST", "/api/v1/enterprise/scim/group-mappings", map[string]any{
		"organization_id": orgB, "team_id": teamManual, "external_id": "admin-ext-" + suffix, "display_name": "人工组-" + suffix,
	}, adminHeaders)
	if w.Code != http.StatusCreated {
		t.Fatalf("admin mapping create: %d %s", w.Code, w.Body.String())
	}
	mappingID := waveDJSON(t, w)["id"].(string)
	// Duplicate mapping and duplicate external id are conflicts.
	if w := waveDDo(h, "POST", "/api/v1/enterprise/scim/group-mappings", map[string]any{"organization_id": orgA, "team_id": teamManual, "external_id": "other-" + suffix}, adminHeaders); w.Code != http.StatusConflict {
		t.Fatalf("double map team: %d %s", w.Code, w.Body.String())
	}
	list := waveDJSON(t, waveDDo(h, "GET", "/api/v1/enterprise/scim/group-mappings?organization_id="+orgB, nil, adminHeaders))
	if items := list["items"].([]any); len(items) != 1 || items[0].(map[string]any)["id"] != mappingID {
		t.Fatalf("mapping list: %v", list)
	}

	// Org A token cannot see or modify org B's mapped group.
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgA}
	headers := waveDBearer(waveDSCIMToken)
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups/"+teamManual, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-org mapped read: %d", w.Code)
	}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Groups/"+teamManual, map[string]any{"Operations": []map[string]any{{"op": "replace", "path": "displayName", "value": "x"}}}, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-org mapped patch: %d", w.Code)
	}
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Groups/"+teamManual, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-org mapped delete: %d", w.Code)
	}

	// Org B token sees the mapped manual team and can sync its members.
	h.Server.cfg.SCIM.OrganizationID = orgB
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Groups/"+teamManual, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("orgB mapped read: %d %s", w.Code, w.Body.String())
	}
	patch := func(id string, ops ...map[string]any) *httptest.ResponseRecorder {
		return waveDDo(h, "PATCH", "/api/v1/scim/v2/Groups/"+id, map[string]any{
			"schemas":    []string{"urn:ietf:params:scim:api:messages:2.0:PatchOp"},
			"Operations": ops,
		}, headers)
	}
	if w := patch(teamManual, map[string]any{"op": "add", "path": "members", "value": []map[string]any{{"value": userB}}}); w.Code != http.StatusOK {
		t.Fatalf("orgB mapped add: %d %s", w.Code, w.Body.String())
	}
	// Deleting an admin-mapped (manual) team is refused even without members.
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Groups/"+teamManual, nil, headers); w.Code != http.StatusConflict {
		t.Fatalf("delete admin-mapped team: %d %s", w.Code, w.Body.String())
	}
	// Deleting the mapping preserves the team and hands SCIM members to manual.
	if w := waveDDo(h, "DELETE", "/api/v1/enterprise/scim/group-mappings/"+mappingID, nil, adminHeaders); w.Code != http.StatusNoContent {
		t.Fatalf("delete mapping: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "teams", "id=$1::uuid", teamManual); n != 1 {
		t.Fatalf("team lost on mapping delete")
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid AND provisioned_by='manual' AND provisioned_group_id IS NULL", teamManual, userB); n != 1 {
		t.Fatalf("member not handed back to manual on mapping delete")
	}
	if w := waveDDo(h, "DELETE", "/api/v1/enterprise/scim/group-mappings/"+mappingID, nil, adminHeaders); w.Code != http.StatusNotFound {
		t.Fatalf("repeat mapping delete: %d", w.Code)
	}
	if n := h.count(t, "audit_logs", "action='scim.group.mapping.create' AND user_id=$1::uuid AND actor_type='human'", adminID); n != 1 {
		t.Fatalf("mapping create audit: %d", n)
	}
	if n := h.count(t, "audit_logs", "action='scim.group.mapping.delete' AND user_id=$1::uuid AND actor_type='human'", adminID); n != 1 {
		t.Fatalf("mapping delete audit: %d", n)
	}

	// Multi-source revocation: same user SCIM-added to two groups; removing one
	// membership leaves the other group membership intact.
	h.Server.cfg.SCIM.OrganizationID = orgA
	create := func(ext string) string {
		body := map[string]any{"externalId": ext, "displayName": ext, "members": []map[string]any{{"value": userA}}}
		w := waveDDo(h, "POST", "/api/v1/scim/v2/Groups", body, headers)
		if w.Code != http.StatusCreated {
			t.Fatalf("create %s: %d %s", ext, w.Code, w.Body.String())
		}
		return waveDJSON(t, w)["id"].(string)
	}
	g1 := create("multi-1-" + suffix)
	g2 := create("multi-2-" + suffix)
	if w := patch(g1, map[string]any{"op": "remove", "path": "members", "value": []map[string]any{{"value": userA}}}); w.Code != http.StatusOK {
		t.Fatalf("remove from g1: %d %s", w.Code, w.Body.String())
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", g1, userA); n != 0 {
		t.Fatalf("g1 membership survived revoke")
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", g2, userA); n != 1 {
		t.Fatalf("g2 membership lost on g1 revoke")
	}
}

// TestSCIMGroupConcurrentTransactionsPG proves duplicate concurrent delivery
// creates exactly one team/mapping and concurrent member adds create one row.
func TestSCIMGroupConcurrentTransactionsPG(t *testing.T) {
	suffix := harnessSuffix(t)
	h := newSCIMGroupHarness(t, nil)
	ctx := context.Background()
	mustQuery := func(sql string, args []any, dest ...any) {
		t.Helper()
		if err := h.Pool.QueryRow(ctx, sql, args...).Scan(dest...); err != nil {
			t.Fatalf("seed %q: %v", sql, err)
		}
	}
	var org string
	mustQuery("INSERT INTO organizations (id, slug, name, isolation_mode) VALUES (gen_random_uuid(), $1, '并发组织', 'portfolio_logical') RETURNING id::text", []any{"sg3-org-" + suffix}, &org)
	var userA string
	mustQuery("INSERT INTO users (id, username, email, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, true, 'member', $3::uuid) RETURNING id::text", []any{"sg3-ua-" + suffix, "sg3-ua-" + suffix + "@example.test", org}, &userA)
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: org}
	headers := waveDBearer(waveDSCIMToken)

	ext := "concurrent-" + suffix
	body := map[string]any{"externalId": ext, "displayName": "并发组-" + suffix}
	const workers = 4
	codes := make([]int, workers)
	ids := make([]string, workers)
	var wg sync.WaitGroup
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			w := waveDDo(h, "POST", "/api/v1/scim/v2/Groups", body, headers)
			codes[i] = w.Code
			if w.Code == http.StatusCreated || w.Code == http.StatusOK {
				ids[i] = waveDJSON(t, w)["id"].(string)
			}
		}(i)
	}
	wg.Wait()
	for i, code := range codes {
		if code != http.StatusCreated && code != http.StatusOK {
			t.Fatalf("concurrent create %d: %d", i, code)
		}
		if ids[i] == "" || ids[i] != ids[0] {
			t.Fatalf("concurrent create returned different ids: %v", ids)
		}
	}
	if n := h.count(t, "teams", "name=$1", "并发组-"+suffix); n != 1 {
		t.Fatalf("concurrent creates produced %d teams", n)
	}
	if n := h.count(t, "scim_group_mappings", "organization_id=$1::uuid AND external_id=$2", org, ext); n != 1 {
		t.Fatalf("concurrent creates produced %d mappings", n)
	}
	groupID := ids[0]

	// Concurrent duplicate member adds must yield one row and one success log.
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Groups/"+groupID, map[string]any{
				"schemas":    []string{"urn:ietf:params:scim:api:messages:2.0:PatchOp"},
				"Operations": []map[string]any{{"op": "add", "path": "members", "value": []map[string]any{{"value": userA}}}},
			}, headers)
			codes[i] = w.Code
		}(i)
	}
	wg.Wait()
	for i, code := range codes {
		if code != http.StatusOK {
			t.Fatalf("concurrent add %d: %d", i, code)
		}
	}
	if n := h.count(t, "team_members", "team_id=$1::uuid AND user_id=$2::uuid", groupID, userA); n != 1 {
		t.Fatalf("concurrent adds produced %d rows", n)
	}
	if n := h.count(t, "scim_sync_logs", "operation='group.member.add' AND status='succeeded' AND external_id=$1 AND username=$2", groupID, userA); n != 1 {
		t.Fatalf("concurrent adds produced %d success logs", n)
	}
}
