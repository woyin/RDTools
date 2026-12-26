package api

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

// Test-only SCIM service tokens. They are plain literals, not deployment
// secrets: the tests build config.SCIMSettings directly.
const (
	waveDSCIMToken         = "scim-test-service-token-aaaaaaaaaaaa"
	waveDSCIMTokenPrevious = "scim-test-service-token-bbbbbbbbbbbb"
)

// newWaveDHarness builds an isolated database and a mux that mounts only the
// routes the E27 tests exercise. It deliberately does not call Server.Handler()
// so the tests keep running while the shared server.go wiring is still pending
// on the integration owner.
func newWaveDHarness(t *testing.T, configure func(*config.Config)) *aiHarness {
	t.Helper()
	h := testingIsolatedHarness(t)
	// The shared harness leaves the token lifetime at zero, which would make a
	// freshly issued OAuth token expire immediately.
	if h.Server.cfg.JWTExpireMin == 0 {
		h.Server.cfg.JWTExpireMin = 60
	}
	if configure != nil {
		configure(&h.Server.cfg)
	}
	mux := http.NewServeMux()
	h.Server.RegisterSCIMRoutes(mux)
	h.Server.RegisterOrganizationRoutes(mux)
	h.Server.RegisterOAuthRoutes(mux)
	mux.HandleFunc("POST /api/v1/auth/login", h.Server.login)
	mux.HandleFunc("GET /api/v1/auth/me", h.Server.me)
	mux.HandleFunc("POST /api/v1/permissions/", h.Server.upsertPermission)
	mux.HandleFunc("PUT /api/v1/permissions/{permissionID}", h.Server.updatePermission)
	mux.HandleFunc("GET /api/v1/audit-logs/", h.Server.listAuditLogs)
	mux.HandleFunc("GET /api/v1/audit-logs/{audit_log_id}", h.Server.getAuditLog)
	mux.HandleFunc("GET /api/v1/work-items/", h.Server.listWorkItems)
	h.Handler = mux
	return h
}

// waveDDo sends a request with explicit headers; a nil headers map means no
// Authorization header at all.
func waveDDo(h *aiHarness, method, path string, body any, headers map[string]string) *httptest.ResponseRecorder {
	var payload []byte
	if body != nil {
		payload, _ = json.Marshal(body)
	}
	request := httptest.NewRequest(method, path, bytes.NewReader(payload))
	request.Header.Set("Content-Type", "application/json")
	for name, value := range headers {
		request.Header.Set(name, value)
	}
	recorder := httptest.NewRecorder()
	h.Handler.ServeHTTP(recorder, request)
	return recorder
}

func waveDBearer(token string) map[string]string {
	return map[string]string{"Authorization": "Bearer " + token}
}

func waveDJSON(t *testing.T, w *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	out := map[string]any{}
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
		t.Fatalf("decode body %q: %v", w.Body.String(), err)
	}
	return out
}

// waveDUser seeds a user with a chosen role and returns its id and a JWT.
func waveDUser(t *testing.T, h *aiHarness, username, role string) (string, string) {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(),
		`INSERT INTO users (id, username, email, is_active, role) VALUES (gen_random_uuid(), $1, $2, true, $3) RETURNING id::text`,
		username, username+"@example.test", role).Scan(&id); err != nil {
		t.Fatalf("seed user %s: %v", username, err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, id, 0, 60)
	if err != nil {
		t.Fatalf("issue token: %v", err)
	}
	return id, token
}

func TestSCIMServiceTokenAuth(t *testing.T) {
	h := newWaveDHarness(t, nil)
	suffix := harnessSuffix(t)
	_, adminToken := waveDUser(t, h, "scim-admin-"+suffix, "admin")

	// Disabled SCIM (the default) answers 404 and ignores any token.
	for _, path := range []string{"/api/v1/scim/v2/Users", "/api/v1/scim/v2/ServiceProviderConfig"} {
		if w := waveDDo(h, "GET", path, nil, waveDBearer(adminToken)); w.Code != http.StatusNotFound {
			t.Fatalf("disabled %s: %d %s", path, w.Code, w.Body.String())
		}
		if w := waveDDo(h, "GET", path, nil, nil); w.Code != http.StatusNotFound {
			t.Fatalf("disabled no token %s: %d", path, w.Code)
		}
	}

	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, PreviousToken: waveDSCIMTokenPrevious}

	// No token, a wrong token and an administrator JWT are all 401 with a
	// WWW-Authenticate challenge, never 500 and never accepted.
	for name, headers := range map[string]map[string]string{
		"missing": nil,
		"wrong":   waveDBearer("not-the-scim-token"),
		"admin":   waveDBearer(adminToken),
	} {
		w := waveDDo(h, "GET", "/api/v1/scim/v2/Users", nil, headers)
		if w.Code != http.StatusUnauthorized {
			t.Fatalf("%s token: %d %s", name, w.Code, w.Body.String())
		}
		if got := w.Header().Get("WWW-Authenticate"); got != "Bearer" {
			t.Fatalf("%s token challenge %q", name, got)
		}
	}

	// The current and the rotating previous token are accepted.
	for _, token := range []string{waveDSCIMToken, waveDSCIMTokenPrevious} {
		w := waveDDo(h, "GET", "/api/v1/scim/v2/Users", nil, waveDBearer(token))
		if w.Code != http.StatusOK {
			t.Fatalf("valid token: %d %s", w.Code, w.Body.String())
		}
		body := waveDJSON(t, w)
		if body["schemas"].([]any)[0] != "urn:ietf:params:scim:api:messages:2.0:ListResponse" {
			t.Fatalf("list schemas: %v", body["schemas"])
		}
	}

	providerConfig := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/ServiceProviderConfig", nil, waveDBearer(waveDSCIMToken)))
	if providerConfig["patch"].(map[string]any)["supported"] != true ||
		providerConfig["filter"].(map[string]any)["supported"] != true ||
		providerConfig["bulk"].(map[string]any)["supported"] != false {
		t.Fatalf("ServiceProviderConfig: %v", providerConfig)
	}

	groups := waveDDo(h, "GET", "/api/v1/scim/v2/Groups", nil, waveDBearer(waveDSCIMToken))
	if groups.Code != http.StatusOK {
		t.Fatalf("groups: %d %s", groups.Code, groups.Body.String())
	}
	groupsBody := waveDJSON(t, groups)
	if groupsBody["totalResults"].(float64) != 0 || len(groupsBody["Resources"].([]any)) != 0 {
		t.Fatalf("groups body: %v", groupsBody)
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("emails.value eq x"), nil, waveDBearer(waveDSCIMToken)); w.Code != http.StatusBadRequest {
		t.Fatalf("unsupported filter: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users?count=500", nil, waveDBearer(waveDSCIMToken)); w.Code != http.StatusBadRequest {
		t.Fatalf("bad count: %d", w.Code)
	}
}

// TestSCIMUserLifecyclePG proves the full provisioning path against PostgreSQL:
// create, idempotent upsert, filter, read, PATCH deactivation with session and
// membership revocation, reactivation, DELETE and the sync/audit trail.
func TestSCIMUserLifecyclePG(t *testing.T) {
	suffix := harnessSuffix(t)
	orgSlug := "scim-org-" + suffix
	var orgID string
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 组织', 'portfolio_logical', true) RETURNING id::text`,
		orgSlug).Scan(&orgID); err != nil {
		t.Fatalf("seed organization: %v", err)
	}
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgID}
	headers := waveDBearer(waveDSCIMToken)
	userName := "scim-user-" + suffix
	email := userName + "@example.test"
	externalID := "ext-" + suffix

	create := func(body map[string]any) *httptest.ResponseRecorder {
		return waveDDo(h, "POST", "/api/v1/scim/v2/Users", body, headers)
	}
	payload := map[string]any{
		"schemas":     []string{"urn:ietf:params:scim:schemas:core:2.0:User"},
		"externalId":  externalID,
		"userName":    userName,
		"displayName": "SCIM 用户",
		"emails":      []map[string]any{{"value": email, "primary": true}},
		"active":      true,
	}
	w := create(payload)
	if w.Code != http.StatusCreated {
		t.Fatalf("create: %d %s", w.Code, w.Body.String())
	}
	created := waveDJSON(t, w)
	userID := created["id"].(string)
	if created["active"] != true || created["userName"] != userName || created["externalId"] != externalID {
		t.Fatalf("created resource: %v", created)
	}
	if meta, ok := created["meta"].(map[string]any); !ok || meta["resourceType"] != "User" {
		t.Fatalf("created meta: %v", created["meta"])
	}

	// The organization from the SCIM config is written onto the account.
	var storedOrg *string
	var storedActive bool
	if err := h.Pool.QueryRow(ctx, `SELECT organization_id::text, is_active FROM users WHERE id=$1::uuid`, userID).Scan(&storedOrg, &storedActive); err != nil {
		t.Fatal(err)
	}
	if storedOrg == nil || *storedOrg != orgID || !storedActive {
		t.Fatalf("stored user org=%v active=%v", storedOrg, storedActive)
	}

	// A repeated userName is an idempotent upsert returning the same row.
	again := create(payload)
	if again.Code != http.StatusCreated {
		t.Fatalf("re-upsert: %d %s", again.Code, again.Body.String())
	}
	if got := waveDJSON(t, again)["id"].(string); got != userID {
		t.Fatalf("idempotent upsert changed id: %s != %s", got, userID)
	}
	var count int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM users WHERE username=$1`, userName).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 1 {
		t.Fatalf("duplicate usernames: %d", count)
	}

	// Filters: userName and externalId equality only.
	list := waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("userName eq "+userName), nil, headers))
	if list["totalResults"].(float64) != 1 {
		t.Fatalf("filter userName: %v", list)
	}
	list = waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("externalId eq "+externalID), nil, headers))
	if list["totalResults"].(float64) != 1 {
		t.Fatalf("filter externalId: %v", list)
	}
	list = waveDJSON(t, waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("userName eq nobody-"+suffix), nil, headers))
	if list["totalResults"].(float64) != 0 {
		t.Fatalf("filter miss: %v", list)
	}

	// Get by id, unknown id and a malformed id.
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+userID, nil, headers); w.Code != http.StatusOK {
		t.Fatalf("get: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/11111111-1111-4111-8111-111111111111", nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("get missing: %d", w.Code)
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/not-a-uuid", nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("get malformed: %d", w.Code)
	}

	// A user outside the SCIM organization is invisible to this token.
	var foreignID string
	if err := h.Pool.QueryRow(ctx, `INSERT INTO users (id, username, email, is_active, role) VALUES (gen_random_uuid(), $1, $2, true, 'member') RETURNING id::text`,
		"foreign-"+suffix, "foreign-"+suffix+"@example.test").Scan(&foreignID); err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+foreignID, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-organization get: %d %s", w.Code, w.Body.String())
	}

	// Give the provisioned account a project membership and a live session.
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, h.ProjectID, userID); err != nil {
		t.Fatal(err)
	}
	sessionToken, err := security.IssueToken(h.Server.cfg.JWTSecret, userID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(sessionToken)); w.Code != http.StatusOK {
		t.Fatalf("session before deactivation: %d %s", w.Code, w.Body.String())
	}

	// PATCH active=false revokes the session and every membership.
	patch := map[string]any{
		"schemas": []string{"urn:ietf:params:scim:api:messages:2.0:PatchOp"},
		"Operations": []map[string]any{
			{"op": "replace", "path": "active", "value": false},
		},
	}
	w = waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+userID, patch, headers)
	if w.Code != http.StatusOK {
		t.Fatalf("patch disable: %d %s", w.Code, w.Body.String())
	}
	if waveDJSON(t, w)["active"] != false {
		t.Fatalf("patch response not inactive: %s", w.Body.String())
	}
	var authEpoch int
	if err := h.Pool.QueryRow(ctx, `SELECT auth_epoch FROM users WHERE id=$1::uuid`, userID).Scan(&authEpoch); err != nil {
		t.Fatal(err)
	}
	if authEpoch != 1 {
		t.Fatalf("auth_epoch after disable: %d", authEpoch)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM project_members WHERE user_id=$1::uuid`, userID).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 0 {
		t.Fatalf("memberships after disable: %d", count)
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(sessionToken)); w.Code != http.StatusUnauthorized {
		t.Fatalf("session after deactivation: %d %s", w.Code, w.Body.String())
	}

	// Unsupported PATCH operations are refused instead of silently ignored.
	for _, body := range []map[string]any{
		{"Operations": []map[string]any{{"op": "replace", "path": "displayName", "value": "x"}}},
		{"Operations": []map[string]any{{"op": "remove", "path": "active"}}},
		{"Operations": []any{}},
	} {
		if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+userID, body, headers); w.Code != http.StatusBadRequest {
			t.Fatalf("bad patch %v: %d %s", body, w.Code, w.Body.String())
		}
	}

	// Reactivation flips active back on.
	reactivate := map[string]any{"Operations": []map[string]any{{"op": "replace", "value": map[string]any{"active": true}}}}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+userID, reactivate, headers); w.Code != http.StatusOK || waveDJSON(t, w)["active"] != true {
		t.Fatalf("reactivate: %d %s", w.Code, w.Body.String())
	}

	// DELETE deprovisions (204) and is 404 afterwards.
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Users/"+userID, nil, headers); w.Code != http.StatusNoContent {
		t.Fatalf("delete: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Users/"+userID, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("delete again: %d", w.Code)
	}
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+userID, nil, headers); w.Code != http.StatusOK || waveDJSON(t, w)["active"] != false {
		t.Fatalf("after delete: %d %s", w.Code, w.Body.String())
	}

	// A conflicting email is a 409 and leaves a failed sync log row.
	conflict := create(map[string]any{"userName": "other-" + suffix, "emails": []map[string]any{{"value": email}}, "active": true})
	if conflict.Code != http.StatusConflict {
		t.Fatalf("conflicting email: %d %s", conflict.Code, conflict.Body.String())
	}
	if w := create(map[string]any{"userName": "no-email-" + suffix}); w.Code != http.StatusUnprocessableEntity {
		t.Fatalf("missing email: %d %s", w.Code, w.Body.String())
	}

	// The sync log records both outcomes and the audit trail records every change.
	var succeeded, failed, provisioned, disabled int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM scim_sync_logs WHERE username=$1 AND status='succeeded'`, userName).Scan(&succeeded); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM scim_sync_logs WHERE username=$1 AND status='failed'`, "other-"+suffix).Scan(&failed); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='scim.user.provision' AND entity_id=$1`, userID).Scan(&provisioned); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM audit_logs WHERE action='scim.user.disable' AND entity_id=$1 AND actor_type='service'`, userID).Scan(&disabled); err != nil {
		t.Fatal(err)
	}
	if succeeded < 3 || failed != 1 || provisioned != 2 || disabled != 2 {
		t.Fatalf("sync/audit counts succeeded=%d failed=%d provisioned=%d disabled=%d", succeeded, failed, provisioned, disabled)
	}
}

// TestSCIMCrossOrganizationIsolationPG proves a SCIM service token scoped to
// organization A cannot rewrite, deactivate or delete a same-named user that
// belongs to organization B (or to no organization), and that the attempt
// leaves the target row untouched.
func TestSCIMCrossOrganizationIsolationPG(t *testing.T) {
	suffix := harnessSuffix(t)
	h := newWaveDHarness(t, nil)
	ctx := context.Background()
	var orgA, orgB string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 甲', 'portfolio_logical', true) RETURNING id::text`,
		"scim-org-a-"+suffix).Scan(&orgA); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM 乙', 'portfolio_logical', true) RETURNING id::text`,
		"scim-org-b-"+suffix).Scan(&orgB); err != nil {
		t.Fatal(err)
	}
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgA}
	headers := waveDBearer(waveDSCIMToken)

	// A user in organization B and an org-less local user with the same
	// userName shape; both must stay out of reach of organization A's token.
	sharedName := "shared-" + suffix
	sharedEmail := "shared-" + suffix + "@example.test"
	var foreignID, unscopedID string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO users (id, username, email, full_name, external_id, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, '原始姓名', 'ext-orig', true, 'member', $3::uuid) RETURNING id::text`,
		sharedName, sharedEmail, orgB).Scan(&foreignID); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO users (id, username, email, full_name, external_id, is_active, role) VALUES (gen_random_uuid(), $1, $2, '无组织', 'ext-unscoped', true, 'member') RETURNING id::text`,
		"unscoped-"+suffix, "unscoped-"+suffix+"@example.test").Scan(&unscopedID); err != nil {
		t.Fatal(err)
	}
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, h.ProjectID, foreignID); err != nil {
		t.Fatal(err)
	}
	foreignToken, err := security.IssueToken(h.Server.cfg.JWTSecret, foreignID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}

	// Cross-organization upsert with the same userName must be a 409 and must
	// not change email, display name, externalId, active, auth_epoch, org or
	// project membership.
	upsert := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"userName":    sharedName,
		"externalId":  "ext-hijack",
		"displayName": "被改写",
		"emails":      []map[string]any{{"value": "hijack-" + suffix + "@example.test", "primary": true}},
		"active":      false,
	}, headers)
	if upsert.Code != http.StatusConflict {
		t.Fatalf("cross-organization SCIM upsert: %d %s", upsert.Code, upsert.Body.String())
	}
	var email, fullName, externalID, storedOrg string
	var active bool
	var authEpoch int
	if err := h.Pool.QueryRow(ctx,
		`SELECT email, coalesce(full_name,''), coalesce(external_id,''), is_active, auth_epoch, organization_id::text FROM users WHERE id=$1::uuid`,
		foreignID).Scan(&email, &fullName, &externalID, &active, &authEpoch, &storedOrg); err != nil {
		t.Fatal(err)
	}
	if email != sharedEmail || fullName != "原始姓名" || externalID != "ext-orig" || !active || authEpoch != 0 || storedOrg != orgB {
		t.Fatalf("cross-organization upsert mutated user: email=%q name=%q ext=%q active=%v epoch=%d org=%q", email, fullName, externalID, active, authEpoch, storedOrg)
	}
	var members int
	if err := h.Pool.QueryRow(ctx, `SELECT count(*) FROM project_members WHERE user_id=$1::uuid`, foreignID).Scan(&members); err != nil || members != 1 {
		t.Fatalf("cross-organization upsert removed memberships: %d %v", members, err)
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(foreignToken)); w.Code != http.StatusOK {
		t.Fatalf("foreign session was revoked: %d %s", w.Code, w.Body.String())
	}

	// The org-less local user cannot be claimed/migrated into organization A.
	claim := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"userName": "unscoped-" + suffix,
		"emails":   []map[string]any{{"value": "unscoped-" + suffix + "@example.test"}},
		"active":   true,
	}, headers)
	if claim.Code != http.StatusConflict {
		t.Fatalf("SCIM claim of org-less user: %d %s", claim.Code, claim.Body.String())
	}
	var unscopedOrg *string
	if err := h.Pool.QueryRow(ctx, `SELECT organization_id::text FROM users WHERE id=$1::uuid`, unscopedID).Scan(&unscopedOrg); err != nil {
		t.Fatal(err)
	}
	if unscopedOrg != nil {
		t.Fatalf("SCIM migrated an org-less user: %q", *unscopedOrg)
	}

	// PATCH active=false and DELETE against a user of organization B are 404 and
	// leave the account active with its session intact.
	patch := map[string]any{"Operations": []map[string]any{{"op": "replace", "path": "active", "value": false}}}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+foreignID, patch, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-organization PATCH disable: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Users/"+foreignID, nil, headers); w.Code != http.StatusNotFound {
		t.Fatalf("cross-organization DELETE: %d %s", w.Code, w.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT is_active, auth_epoch FROM users WHERE id=$1::uuid`, foreignID).Scan(&active, &authEpoch); err != nil {
		t.Fatal(err)
	}
	if !active || authEpoch != 0 {
		t.Fatalf("cross-organization PATCH/DELETE changed the account: active=%v epoch=%d", active, authEpoch)
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(foreignToken)); w.Code != http.StatusOK {
		t.Fatalf("foreign session revoked by cross-organization PATCH/DELETE: %d %s", w.Code, w.Body.String())
	}

	// Positive control: an in-organization upsert still updates the same row.
	var sameID string
	if err := h.Pool.QueryRow(ctx,
		`INSERT INTO users (id, username, email, full_name, is_active, role, organization_id) VALUES (gen_random_uuid(), $1, $2, '本组织', true, 'member', $3::uuid) RETURNING id::text`,
		"local-"+suffix, "local-"+suffix+"@example.test", orgA).Scan(&sameID); err != nil {
		t.Fatal(err)
	}
	ok := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"userName":    "local-" + suffix,
		"displayName": "更新后",
		"emails":      []map[string]any{{"value": "local-updated-" + suffix + "@example.test"}},
		"active":      true,
	}, headers)
	if ok.Code != http.StatusCreated || waveDJSON(t, ok)["id"].(string) != sameID {
		t.Fatalf("in-organization upsert: %d %s", ok.Code, ok.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(full_name,'') FROM users WHERE id=$1::uuid`, sameID).Scan(&fullName); err != nil || fullName != "更新后" {
		t.Fatalf("in-organization upsert did not update: %q %v", fullName, err)
	}
}
