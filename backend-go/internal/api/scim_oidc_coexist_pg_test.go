package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/security"
)

func seedCoexistOrg(t *testing.T, h *aiHarness, slug string) string {
	t.Helper()
	var id string
	if err := h.Pool.QueryRow(context.Background(),
		`INSERT INTO organizations (id, slug, name, isolation_mode, scim_enabled) VALUES (gen_random_uuid(), $1, 'SCIM OIDC 共存', 'portfolio_logical', true) RETURNING id::text`,
		slug).Scan(&id); err != nil {
		t.Fatal(err)
	}
	return id
}

func scimFilter(t *testing.T, h *aiHarness, headers map[string]string, filter string) map[string]any {
	t.Helper()
	w := waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape(filter), nil, headers)
	if w.Code != http.StatusOK {
		t.Fatalf("scim filter: %d %s", w.Code, w.Body.String())
	}
	return waveDJSON(t, w)
}

// TestSCIMOIDCCoexistencePG pins the SCIM/OIDC separation on one account:
// SCIM create -> OAuth rebind -> SCIM update -> SSO still resolves the same
// account -> SCIM externalId lookup works -> deactivation revokes access while
// preserving both identities. The login binding must never surface on any SCIM
// path or overwrite the SCIM externalId.
func TestSCIMOIDCCoexistencePG(t *testing.T) {
	h, idp, complete := newOAuthRebindHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	orgID := seedCoexistOrg(t, h, "scim-oidc-"+suffix)
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgID}
	headers := waveDBearer(waveDSCIMToken)
	userName := "coexist-" + suffix
	email := userName + "@example.test"
	externalID := "idp-ext-" + suffix
	subject := idp.issuer + "|idp-subject-1"
	binding := "oidc:" + subject

	create := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": externalID, "userName": userName, "displayName": "初始",
		"emails": []map[string]any{{"value": email, "primary": true}}, "active": true,
	}, headers)
	if create.Code != http.StatusCreated {
		t.Fatalf("scim create: %d %s", create.Code, create.Body.String())
	}
	userID := waveDJSON(t, create)["id"].(string)
	if _, err := h.Pool.Exec(ctx, `INSERT INTO project_members (id, project_id, user_id, role) VALUES (gen_random_uuid(), $1::uuid, $2::uuid, 'member')`, h.ProjectID, userID); err != nil {
		t.Fatal(err)
	}
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, userID, 0, 60)
	if err != nil {
		t.Fatal(err)
	}

	// Bind the OIDC login identity to the SCIM-provisioned account (P07 rebind).
	conf := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(token))
	if conf.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", conf.Code, conf.Body.String())
	}
	code, _ := waveDJSON(t, conf)["confirmation_code"].(string)
	idp.email = email
	if w := complete(code); w.Code != http.StatusOK {
		t.Fatalf("rebind: %d %s", w.Code, w.Body.String())
	}
	assertBindings := func(wantLogin, wantSCIM string) {
		t.Helper()
		var login, scim string
		if err := h.Pool.QueryRow(ctx, `SELECT coalesce(external_id,''), coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, userID).Scan(&login, &scim); err != nil {
			t.Fatal(err)
		}
		if login != wantLogin || scim != wantSCIM {
			t.Fatalf("bindings login=%q scim=%q, want login=%q scim=%q", login, scim, wantLogin, wantSCIM)
		}
	}
	assertBindings(binding, externalID)

	// Every SCIM read path exposes only the IdP externalId.
	got := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+userID, nil, headers)
	if got.Code != http.StatusOK {
		t.Fatalf("scim get: %d %s", got.Code, got.Body.String())
	}
	if body := waveDJSON(t, got); body["externalId"] != externalID || strings.Contains(got.Body.String(), "oidc:") || strings.Contains(got.Body.String(), subject) {
		t.Fatalf("SCIM get leaked login binding: %s", got.Body.String())
	}
	if list := scimFilter(t, h, headers, "externalId eq "+externalID); list["totalResults"].(float64) != 1 {
		t.Fatalf("externalId filter lost the user: %v", list)
	}
	if list := scimFilter(t, h, headers, "externalId eq "+binding); list["totalResults"].(float64) != 0 {
		t.Fatalf("externalId filter matched the login binding: %v", list)
	}
	byName := waveDDo(h, "GET", "/api/v1/scim/v2/Users?filter="+url.QueryEscape("userName eq "+userName), nil, headers)
	if byName.Code != http.StatusOK || waveDJSON(t, byName)["totalResults"].(float64) != 1 || strings.Contains(byName.Body.String(), "oidc:") {
		t.Fatalf("userName filter: %d %s", byName.Code, byName.Body.String())
	}

	// A SCIM update must not clobber the login binding or the SCIM externalId.
	upd := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": externalID, "userName": userName, "displayName": "更新",
		"emails": []map[string]any{{"value": email, "primary": true}}, "active": true,
	}, headers)
	if upd.Code != http.StatusCreated || waveDJSON(t, upd)["externalId"] != externalID || strings.Contains(upd.Body.String(), "oidc:") {
		t.Fatalf("scim update: %d %s", upd.Code, upd.Body.String())
	}
	assertBindings(binding, externalID)

	// SSO still resolves the same account after the SCIM update.
	sso := complete("")
	if sso.Code != http.StatusOK {
		t.Fatalf("SSO after SCIM update: %d %s", sso.Code, sso.Body.String())
	}
	if id := waveDJSON(t, sso)["user"].(map[string]any)["id"]; id != userID {
		t.Fatalf("SSO resolved %v, want %s", id, userID)
	}
	ssoToken, _ := waveDJSON(t, sso)["access_token"].(string)
	if ssoToken == "" {
		t.Fatal("SSO returned no access token")
	}

	// Deactivation revokes sessions and memberships, preserves both identities.
	patch := func(active bool) *httptest.ResponseRecorder {
		return waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+userID, map[string]any{
			"Operations": []map[string]any{{"op": "replace", "path": "active", "value": active}},
		}, headers)
	}
	if w := patch(false); w.Code != http.StatusOK || waveDJSON(t, w)["externalId"] != externalID || strings.Contains(w.Body.String(), "oidc:") {
		t.Fatalf("scim disable: %d %s", w.Code, w.Body.String())
	}
	assertBindings(binding, externalID)
	var epoch int
	if err := h.Pool.QueryRow(ctx, `SELECT auth_epoch FROM users WHERE id=$1::uuid`, userID).Scan(&epoch); err != nil || epoch != 2 {
		t.Fatalf("epoch after disable=%d err=%v", epoch, err)
	}
	if n := h.count(t, "project_members", "user_id=$1::uuid", userID); n != 0 {
		t.Fatalf("memberships after disable: %d", n)
	}
	if w := waveDDo(h, "GET", "/api/v1/auth/me", nil, waveDBearer(ssoToken)); w.Code != http.StatusUnauthorized {
		t.Fatalf("session after disable: %d %s", w.Code, w.Body.String())
	}
	if w := complete(""); w.Code != http.StatusForbidden {
		t.Fatalf("SSO on disabled account: %d %s", w.Code, w.Body.String())
	}
	// Reactivation restores SSO on the same account.
	if w := patch(true); w.Code != http.StatusOK {
		t.Fatalf("scim reactivate: %d %s", w.Code, w.Body.String())
	}
	assertBindings(binding, externalID)
	if w := complete(""); w.Code != http.StatusOK || waveDJSON(t, w)["user"].(map[string]any)["id"] != userID {
		t.Fatalf("SSO after reactivate: %d %s", w.Code, w.Body.String())
	}
	// DELETE deprovisions without clearing either identifier.
	if w := waveDDo(h, "DELETE", "/api/v1/scim/v2/Users/"+userID, nil, headers); w.Code != http.StatusNoContent {
		t.Fatalf("scim delete: %d %s", w.Code, w.Body.String())
	}
	assertBindings(binding, externalID)
	if w := complete(""); w.Code != http.StatusForbidden {
		t.Fatalf("SSO after SCIM delete: %d %s", w.Code, w.Body.String())
	}

	// Audit records carry the SCIM externalId, never the login binding.
	var changes string
	if err := h.Pool.QueryRow(ctx, `SELECT changes FROM audit_logs WHERE action='scim.user.provision' AND entity_id=$1 ORDER BY created_at DESC LIMIT 1`, userID).Scan(&changes); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(changes, externalID) || strings.Contains(changes, "oidc:") {
		t.Fatalf("scim provision audit leaked login binding: %s", changes)
	}
	var disableChanges string
	if err := h.Pool.QueryRow(ctx, `SELECT changes FROM audit_logs WHERE action='scim.user.disable' AND entity_id=$1 ORDER BY created_at DESC LIMIT 1`, userID).Scan(&disableChanges); err != nil {
		t.Fatal(err)
	}
	if strings.Contains(disableChanges, "oidc:") {
		t.Fatalf("scim disable audit leaked login binding: %s", disableChanges)
	}
}

// TestSCIMOIDCReverseCoexistencePG covers the opposite arrival order: the
// account is created by OIDC login first, then SCIM provisions the same
// userName with an externalId. The login binding must survive and SSO must
// still resolve the same account.
func TestSCIMOIDCReverseCoexistencePG(t *testing.T) {
	h, idp, complete := newOAuthRebindHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	orgID := seedCoexistOrg(t, h, "scim-oidc-rev-"+suffix)
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgID}
	h.Server.cfg.OAuth.OIDCOrganizationID = orgID
	headers := waveDBearer(waveDSCIMToken)
	email := "reverse-" + suffix + "@example.test"
	userName := "reverse-" + suffix
	idp.email = email

	first := complete("")
	if first.Code != http.StatusOK {
		t.Fatalf("initial SSO: %d %s", first.Code, first.Body.String())
	}
	firstBody := waveDJSON(t, first)
	userID := firstBody["user"].(map[string]any)["id"].(string)
	subject := idp.issuer + "|idp-subject-1"
	binding := "oidc:" + subject
	var login, scim string
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(external_id,''), coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, userID).Scan(&login, &scim); err != nil {
		t.Fatal(err)
	}
	if login != binding || scim != "" {
		t.Fatalf("OIDC-created account bindings login=%q scim=%q", login, scim)
	}

	externalID := "idp-rev-ext-" + suffix
	upsert := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": externalID, "userName": userName, "displayName": "反向",
		"emails": []map[string]any{{"value": email, "primary": true}}, "active": true,
	}, headers)
	if upsert.Code != http.StatusCreated {
		t.Fatalf("SCIM upsert after SSO: %d %s", upsert.Code, upsert.Body.String())
	}
	if body := waveDJSON(t, upsert); body["id"] != userID || body["externalId"] != externalID || strings.Contains(upsert.Body.String(), "oidc:") {
		t.Fatalf("SCIM upsert response: %s", upsert.Body.String())
	}
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(external_id,''), coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, userID).Scan(&login, &scim); err != nil {
		t.Fatal(err)
	}
	if login != binding || scim != externalID {
		t.Fatalf("bindings after reverse upsert login=%q scim=%q", login, scim)
	}
	if list := scimFilter(t, h, headers, "externalId eq "+externalID); list["totalResults"].(float64) != 1 {
		t.Fatalf("reverse externalId filter: %v", list)
	}
	again := complete("")
	if again.Code != http.StatusOK || waveDJSON(t, again)["user"].(map[string]any)["id"] != userID {
		t.Fatalf("SSO after reverse SCIM upsert: %d %s", again.Code, again.Body.String())
	}
}

// TestSCIMOIDCConflictAndIsolationPG proves a SCIM externalId conflict is a
// 409 that leaves both accounts untouched, and an organization-scoped SCIM
// token cannot read, filter, rewrite or disable another organization's account.
func TestSCIMOIDCConflictAndIsolationPG(t *testing.T) {
	h, idp, complete := newOAuthRebindHarness(t)
	ctx := context.Background()
	suffix := harnessSuffix(t)
	orgA := seedCoexistOrg(t, h, "scim-oidc-a-"+suffix)
	orgB := seedCoexistOrg(t, h, "scim-oidc-b-"+suffix)
	h.Server.cfg.SCIM = config.SCIMSettings{Enabled: true, Token: waveDSCIMToken, OrganizationID: orgA}
	headersA := waveDBearer(waveDSCIMToken)
	headersB := headersA

	createUser := func(userName, email, externalID string) string {
		t.Helper()
		resp := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
			"externalId": externalID, "userName": userName,
			"emails": []map[string]any{{"value": email, "primary": true}}, "active": true,
		}, headersA)
		if resp.Code != http.StatusCreated {
			t.Fatalf("create %s: %d %s", userName, resp.Code, resp.Body.String())
		}
		return waveDJSON(t, resp)["id"].(string)
	}
	name1, name2 := "conflict-a-"+suffix, "conflict-b-"+suffix
	email1 := name1 + "@example.test"
	ext1, ext2 := "idp-a-"+suffix, "idp-b-"+suffix
	user1 := createUser(name1, email1, ext1)
	user2 := createUser(name2, name2+"@example.test", ext2)
	if user1 == user2 {
		t.Fatal("distinct users collided")
	}
	// Bind OIDC to user1 so the conflict check also proves the binding survives.
	subject := idp.issuer + "|idp-subject-1"
	binding := "oidc:" + subject
	token, err := security.IssueToken(h.Server.cfg.JWTSecret, user1, 0, 60)
	if err != nil {
		t.Fatal(err)
	}
	conf := waveDDo(h, "POST", "/api/v1/auth/oauth/rebind/confirmations", map[string]any{"provider": "oidc", "subject": subject}, waveDBearer(token))
	if conf.Code != http.StatusCreated {
		t.Fatalf("confirmation: %d %s", conf.Code, conf.Body.String())
	}
	code, _ := waveDJSON(t, conf)["confirmation_code"].(string)
	idp.email = email1
	if w := complete(code); w.Code != http.StatusOK {
		t.Fatalf("rebind: %d %s", w.Code, w.Body.String())
	}

	// Reusing user2's externalId on user1 is a 409; neither account changes.
	conflict := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": ext2, "userName": name1,
		"emails": []map[string]any{{"value": email1, "primary": true}}, "active": true,
	}, headersA)
	if conflict.Code != http.StatusConflict {
		t.Fatalf("externalId conflict: %d %s", conflict.Code, conflict.Body.String())
	}
	var login1, scim1, scim2 string
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(external_id,''), coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, user1).Scan(&login1, &scim1); err != nil {
		t.Fatal(err)
	}
	if err := h.Pool.QueryRow(ctx, `SELECT coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, user2).Scan(&scim2); err != nil {
		t.Fatal(err)
	}
	if login1 != binding || scim1 != ext1 || scim2 != ext2 {
		t.Fatalf("conflict mutated accounts login1=%q scim1=%q scim2=%q", login1, scim1, scim2)
	}
	// Creating a brand new userName with an already used externalId is also 409.
	fresh := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": ext1, "userName": "fresh-" + suffix,
		"emails": []map[string]any{{"value": "fresh-" + suffix + "@example.test", "primary": true}}, "active": true,
	}, headersA)
	if fresh.Code != http.StatusConflict {
		t.Fatalf("duplicate externalId create: %d %s", fresh.Code, fresh.Body.String())
	}

	// Organization B cannot see or touch organization A's user.
	h.Server.cfg.SCIM.OrganizationID = orgB
	if w := waveDDo(h, "GET", "/api/v1/scim/v2/Users/"+user1, nil, headersB); w.Code != http.StatusNotFound {
		t.Fatalf("cross-org get: %d %s", w.Code, w.Body.String())
	}
	if list := scimFilter(t, h, headersB, "externalId eq "+ext1); list["totalResults"].(float64) != 0 {
		t.Fatalf("cross-org externalId filter leaked user: %v", list)
	}
	if w := waveDDo(h, "POST", "/api/v1/scim/v2/Users", map[string]any{
		"externalId": ext1, "userName": name1,
		"emails": []map[string]any{{"value": email1, "primary": true}}, "active": false,
	}, headersB); w.Code != http.StatusConflict {
		t.Fatalf("cross-org upsert: %d %s", w.Code, w.Body.String())
	}
	if w := waveDDo(h, "PATCH", "/api/v1/scim/v2/Users/"+user1, map[string]any{
		"Operations": []map[string]any{{"op": "replace", "path": "active", "value": false}},
	}, headersB); w.Code != http.StatusNotFound {
		t.Fatalf("cross-org disable: %d %s", w.Code, w.Body.String())
	}
	var active bool
	var epoch int
	if err := h.Pool.QueryRow(ctx, `SELECT is_active, auth_epoch, coalesce(external_id,''), coalesce(scim_external_id,'') FROM users WHERE id=$1::uuid`, user1).Scan(&active, &epoch, &login1, &scim1); err != nil {
		t.Fatal(err)
	}
	if !active || epoch != 1 || login1 != binding || scim1 != ext1 {
		t.Fatalf("cross-org SCIM mutated user: active=%v epoch=%d login=%q scim=%q", active, epoch, login1, scim1)
	}
}
